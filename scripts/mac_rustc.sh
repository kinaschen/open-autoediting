#!/usr/bin/env bash
# Procedural macros run on the build host. Applying the app's deployment
# target to their dylibs can make rustc unable to read them with SDK 27.
for arg in "$@"; do
  case "$arg" in
    proc-macro|--crate-type=proc-macro)
      unset MACOSX_DEPLOYMENT_TARGET
      break
      ;;
  esac
done
exec "$@"
