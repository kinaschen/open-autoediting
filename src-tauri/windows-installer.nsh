; Keep the Windows folder stable independently of the installer display name.
!define MUI_CUSTOMFUNCTION_GUIINIT UseEnglishInstallFolder

Function UseEnglishInstallFolder
  StrCmp $INSTDIR "$LOCALAPPDATA\$(^Name)" 0 done
  Push $0
  ReadRegStr $0 HKCU "Software\openautoediting\$(^Name)" ""
  StrCmp $0 "" 0 restore
  StrCpy $INSTDIR "$LOCALAPPDATA\open-autoediting"
  restore:
  Pop $0
  done:
FunctionEnd

; Silent installations skip the Modern UI callback.
!macro NSIS_HOOK_PREINSTALL
  IfSilent 0 +2
  Call UseEnglishInstallFolder
!macroend
