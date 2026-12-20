; Offer to enable WSL2 at the end of an interactive installation, while we are
; already elevated.
;
; Windows cannot run bioinformatics tools natively -- bioconda publishes no
; win-64 packages -- so local execution needs a Linux userland. Enabling the
; Windows features for that is a machine-wide operation requiring administrator
; rights, which the installer has and the application deliberately does not.
;
; It also changes the whole computer: the Virtual Machine Platform keeps some
; other virtualization software from working, and Windows has to restart. So
; the step never runs during an update, in a passive (/P) or a silent install,
; or where WSL already answers, and otherwise asks first, with No as the
; default. A person who only runs on the cloud needs none of it.
;
; Everything after this point (importing the distribution, installing the
; engine) needs no elevation at all, so the app itself runs unprivileged.
;
; This is best-effort by design. A failure or a No here is not an installation
; failure: the app detects the situation at first run, explains how to enable
; WSL later, and offers cloud execution instead.

; GetOptions reads the installer's own command line. Tauri's template includes
; it already; the include guard makes this a no-op there.
!include FileFunc.nsh

; The folder that holds the 64-bit wsl.exe and dism.exe, in $3.
;
; The installer and the uninstaller are 32-bit programs (Tauri builds them
; from NSIS's x86 stub). On 64-bit Windows such a program asking for
; System32 is handed SysWOW64, which has no wsl.exe at all and a 32-bit
; dism.exe that refuses to service a 64-bit system. Sysnative is the real
; System32 as a 32-bit program sees it.
!macro BIONODULO_SYSTEM_FOLDER
  ${If} ${RunningX64}
    StrCpy $3 "$WINDIR\Sysnative"
  ${Else}
    StrCpy $3 "$SYSDIR"
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Checking for Windows Subsystem for Linux..."
  ; The updater runs this installer with /UPDATE: an update must not change a
  ; Windows setting the person never chose, or turn WSL back on after they
  ; turned it off. UpdateMode is the template's variable for that flag.
  ${If} $UpdateMode = 1
    DetailPrint "Update: WSL is left as it is."
    Goto wsl_done
  ${EndIf}
  !insertmacro BIONODULO_SYSTEM_FOLDER

  ; A non-zero exit means WSL is absent or its features are disabled. wsl.exe
  ; exists as a stub even then, so presence of the binary proves nothing.
  nsExec::ExecToStack '"$3\wsl.exe" --status'
  Pop $0
  ${If} $0 == 0
    DetailPrint "WSL is already enabled."
    Goto wsl_done
  ${EndIf}

  ; Nobody can be asked in a passive or a silent install, and No is the answer
  ; that changes nothing. /P is read from the command line here, so the hook
  ; does not depend on what the template calls its own copy of the flag.
  ClearErrors
  ${GetOptions} $CMDLINE "/P" $R9
  ${IfNot} ${Errors}
    DetailPrint "Passive install: WSL is not enabled. Local execution can be set up later."
    Goto wsl_done
  ${EndIf}
  ${If} ${Silent}
    DetailPrint "Silent install: WSL is not enabled. Local execution can be set up later."
    Goto wsl_done
  ${EndIf}

  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 \
    "BioNodulo can run workflows on this computer through the Windows Subsystem \
     for Linux (WSL2), which is not turned on yet.$\n$\n\
     Turning it on changes a Windows setting for the whole computer: some other \
     virtualization software does not work beside it, and Windows has to restart. \
     Workflows on the cloud need none of this.$\n$\n\
     Turn on WSL2 now? You can also do it later: BioNodulo explains how when you \
     set up local execution." \
    /SD IDNO IDYES wsl_enable
  DetailPrint "WSL2 was not enabled. Workflows run on the cloud; local execution can be set up later."
  Goto wsl_done

wsl_enable:
  DetailPrint "Enabling WSL2 (this may take a few minutes)..."

  ; Preferred path on Windows 11: enables both features and installs the
  ; kernel. --no-distribution keeps us from installing an Ubuntu the user did
  ; not ask for; BioNodulo imports its own private distribution later.
  nsExec::ExecToLog '"$3\wsl.exe" --install --no-distribution'
  Pop $0
  ${If} $0 == 0
    StrCpy $1 "1"
    Goto wsl_enabled
  ${EndIf}

  ; Fallback for builds whose wsl.exe predates --no-distribution: enable the
  ; two optional components directly. This is exactly what `wsl --install`
  ; does, and it needs neither the Store nor the network.
  DetailPrint "Falling back to enabling Windows features directly..."
  nsExec::ExecToLog '"$3\dism.exe" /online /enable-feature \
    /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart'
  Pop $0
  nsExec::ExecToLog '"$3\dism.exe" /online /enable-feature \
    /featurename:VirtualMachinePlatform /all /norestart'
  Pop $2

  ; 3010 is "success, reboot required" and is the normal outcome here.
  ${If} $0 == 0
  ${OrIf} $0 == 3010
    ${If} $2 == 0
    ${OrIf} $2 == 3010
      StrCpy $1 "1"
      Goto wsl_enabled
    ${EndIf}
  ${EndIf}

  DetailPrint "Could not enable WSL2 automatically."
  MessageBox MB_OK|MB_ICONINFORMATION \
    "BioNodulo could not enable WSL2 on this PC, so workflows cannot run locally yet.$\n$\n\
     This usually means hardware virtualization is turned off in the BIOS or UEFI \
     settings, or that company policy restricts it.$\n$\n\
     You can still run workflows on the cloud, which needs no setup."
  Goto wsl_done

wsl_enabled:
  ; The features are enabled but the subsystem is not usable until Windows
  ; restarts. Record it so first run can say so plainly instead of failing with
  ; a confusing error.
  WriteRegStr HKLM "Software\BioNodulo" "WslRebootPending" "1"
  DetailPrint "WSL2 enabled. A restart is required before workflows can run locally."
  MessageBox MB_OK|MB_ICONINFORMATION \
    "BioNodulo enabled WSL2 so workflows can run on this PC.$\n$\n\
     Please restart Windows to finish. Until then, workflows will run on the cloud."

wsl_done:
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ; The private distribution holds the local workspace, so unregistering it
  ; deletes every local run result. Do it only when the user ticked "delete
  ; application data", and never during an update: the updater does not run
  ; this, but a newer installer started by hand offers to uninstall the old
  ; version first, and that must not wipe results. The two variables come from
  ; Tauri's installer template, which uses the same pair for its own app data.
  ; Unticked, the distribution stays on disk (several GB) for a reinstall.
  ; WSL itself is always left enabled: it is a Windows feature the user may
  ; rely on elsewhere.
  ${If} $DeleteAppDataCheckboxState = 1
  ${AndIf} $UpdateMode <> 1
    !insertmacro BIONODULO_SYSTEM_FOLDER
    nsExec::ExecToLog '"$3\wsl.exe" --unregister BioNodulo'
    Pop $0
  ${EndIf}
  DeleteRegValue HKLM "Software\BioNodulo" "WslRebootPending"
!macroend
