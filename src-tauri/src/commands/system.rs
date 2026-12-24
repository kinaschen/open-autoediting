use serde::Serialize;

#[derive(Default, Serialize, Debug)]
#[serde(rename_all = "camelCase")]
pub struct Overview {
    cpu: String,
    integrated: Vec<String>,
    discrete: Vec<String>,
    unknown: Vec<String>,
    detected: bool,
}

#[tauri::command]
pub async fn system_overview() -> Result<Overview, String> {
    tauri::async_runtime::spawn_blocking(detect)
        .await
        .map_err(|e| e.to_string())
}

#[cfg(all(windows, target_arch = "x86_64"))]
fn detect() -> Overview {
    use std::arch::x86_64::__cpuid;
    let mut result = Overview::default();
    if __cpuid(0x80000000).eax >= 0x80000004 {
        let mut brand = Vec::new();
        for code in 0x80000002..=0x80000004 {
            let data = __cpuid(code);
            for value in [data.eax, data.ebx, data.ecx, data.edx] {
                brand.extend(value.to_le_bytes());
            }
        }
        result.cpu = String::from_utf8_lossy(&brand)
            .trim_matches('\0')
            .trim()
            .to_owned();
    }
    result.detected = windows_gpus(&mut result).is_ok();
    result
}

#[cfg(all(windows, target_arch = "x86_64"))]
fn windows_gpus(result: &mut Overview) -> windows::core::Result<()> {
    use windows::{
        core::{s, w, Error, Interface, GUID, HRESULT},
        Win32::{
            Graphics::DXCore::*,
            System::LibraryLoader::{GetProcAddress, LoadLibraryExW, LOAD_LIBRARY_SEARCH_SYSTEM32},
        },
    };
    type CreateFactory =
        unsafe extern "system" fn(*const GUID, *mut *mut std::ffi::c_void) -> HRESULT;

    fn property(adapter: &IDXCoreAdapter, key: DXCoreAdapterProperty) -> Option<Vec<u8>> {
        // The driver provides the byte count for each property, including the UTF-8 name.
        unsafe {
            let len = adapter.GetPropertySize(key).ok()?;
            if !(1..=65536).contains(&len) {
                return None;
            }
            let mut bytes = vec![0u8; len];
            adapter
                .GetProperty(key, len, bytes.as_mut_ptr().cast())
                .ok()?;
            Some(bytes)
        }
    }

    // Resolve DXCore at runtime so older Windows systems can still start the editor.
    // Keep the library loaded for the lifetime of its COM interfaces.
    unsafe {
        let library = LoadLibraryExW(w!("dxcore.dll"), None, LOAD_LIBRARY_SEARCH_SYSTEM32)?;
        let proc = GetProcAddress(library, s!("DXCoreCreateAdapterFactory"))
            .ok_or_else(Error::from_win32)?;
        let create: CreateFactory = std::mem::transmute(proc);
        let mut raw = std::ptr::null_mut();
        create(&IDXCoreAdapterFactory::IID, &mut raw).ok()?;
        let factory = IDXCoreAdapterFactory::from_raw(raw);
        let adapters: IDXCoreAdapterList =
            factory.CreateAdapterList(&[DXCORE_ADAPTER_ATTRIBUTE_D3D11_GRAPHICS])?;
        for index in 0..adapters.GetAdapterCount() {
            let gpu: IDXCoreAdapter = adapters.GetAdapter(index)?;
            let flag = |key| property(&gpu, key).and_then(|bytes| bytes.first().copied());
            if flag(IsHardware) == Some(0) {
                continue;
            }
            let name = property(&gpu, DriverDescription)
                .map(|bytes| {
                    String::from_utf8_lossy(&bytes)
                        .trim_matches('\0')
                        .trim()
                        .to_owned()
                })
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| format!("GPU {}", index + 1));
            match flag(IsIntegrated) {
                Some(1) => result.integrated.push(name),
                Some(0) => result.discrete.push(name),
                _ => result.unknown.push(name),
            }
        }
    }
    Ok(())
}

#[cfg(target_os = "macos")]
fn detect() -> Overview {
    let mut result = Overview::default();
    let Ok(out) = std::process::Command::new("/usr/sbin/system_profiler")
        .args(["SPHardwareDataType", "SPDisplaysDataType", "-json"])
        .output()
    else {
        return result;
    };
    let Ok(json) = serde_json::from_slice::<serde_json::Value>(&out.stdout) else {
        return result;
    };
    let hardware = &json["SPHardwareDataType"][0];
    result.cpu = hardware["chip_type"]
        .as_str()
        .or_else(|| hardware["cpu_type"].as_str())
        .unwrap_or_default()
        .to_owned();
    if let Some(gpus) = json["SPDisplaysDataType"].as_array() {
        result.detected = true;
        for gpu in gpus {
            let name = gpu["sppci_model"]
                .as_str()
                .or_else(|| gpu["_name"].as_str())
                .unwrap_or("GPU")
                .to_owned();
            if name.starts_with("Apple M") || gpu["sppci_bus"] == "spdisplays_builtin" {
                result.integrated.push(name);
            } else if gpu["sppci_bus"] == "spdisplays_pcie" {
                result.discrete.push(name);
            } else {
                result.unknown.push(name);
            }
        }
    }
    result
}

#[cfg(not(any(target_os = "macos", all(windows, target_arch = "x86_64"))))]
fn detect() -> Overview {
    Overview::default()
}

#[cfg(test)]
mod tests {
    #[test]
    fn overview_is_serializable() {
        let info = super::detect();
        assert!(serde_json::to_value(info).unwrap()["integrated"].is_array());
    }
}

#[tauri::command]
pub fn get_disk_free_space(path: Option<String>) -> Result<u64, String> {
    let target_str = path.unwrap_or_else(|| ".".to_string());
    let path_obj = std::path::Path::new(&target_str);
    let target = if path_obj.exists() {
        path_obj.to_path_buf()
    } else if let Some(parent) = path_obj.parent() {
        parent.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_else(|_| std::path::PathBuf::from("."))
    };

    #[cfg(unix)]
    {
        use std::process::Command;
        let mut cmd = Command::new("df");
        cmd.arg("-k").arg(&target);
        crate::utils::process::apply_no_window(&mut cmd);
        if let Ok(output) = cmd.output() {
            if output.status.success() {
                let stdout = String::from_utf8_lossy(&output.stdout);
                let lines: Vec<&str> = stdout.lines().collect();
                if lines.len() >= 2 {
                    let fields: Vec<&str> = lines[1].split_whitespace().collect();
                    if fields.len() >= 4 {
                        if let Ok(kb) = fields[3].parse::<u64>() {
                            return Ok(kb * 1024);
                        }
                    }
                }
            }
        }
        Err("无法读取 macOS/Linux 磁盘空间信息。".to_string())
    }

    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let mut wide: Vec<u16> = target.as_os_str().encode_wide().collect();
        wide.push(0);

        let mut free_bytes_available: u64 = 0;
        let mut total_bytes: u64 = 0;
        let mut total_free_bytes: u64 = 0;

        extern "system" {
            fn GetDiskFreeSpaceExW(
                lpDirectoryName: *const u16,
                lpFreeBytesAvailableToCaller: *mut u64,
                lpTotalNumberOfBytes: *mut u64,
                lpTotalNumberOfFreeBytes: *mut u64,
            ) -> i32;
        }

        unsafe {
            let res = GetDiskFreeSpaceExW(
                wide.as_ptr(),
                &mut free_bytes_available,
                &mut total_bytes,
                &mut total_free_bytes,
            );
            if res != 0 {
                return Ok(free_bytes_available);
            }
        }
        Err("无法读取 Windows 磁盘空间信息。".to_string())
    }

    #[cfg(not(any(unix, windows)))]
    {
        Err("不支持的操作系统".to_string())
    }
}
