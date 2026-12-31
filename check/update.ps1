# update.ps1 <shots> <new version>   takes the update the installed app offers: presses its buttons, waits until the app is back in the new version
param($Shots, $To, $Max = 900)
$ErrorActionPreference = 'Continue'; Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing; New-Item -ItemType Directory -Force $Shots | Out-Null
$A = [System.Windows.Automation.AutomationElement]; $T = [System.Windows.Automation.TreeScope]; $All = [System.Windows.Automation.Condition]::TrueCondition
function Shot($n) { $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $m = New-Object System.Drawing.Bitmap $b.Width, $b.Height; [System.Drawing.Graphics]::FromImage($m).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); $m.Save("$Shots\$n.png") }
# every window of the app, the native question included
function Parts { foreach ($p in @(Get-Process bionodulo-desktop -ErrorAction SilentlyContinue)) { $c = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $p.Id); foreach ($w in $A::RootElement.FindAll($T::Children, $c)) { $w.FindAll($T::Descendants, $All) } } }
# the editor's button and the one of the native question read the same; the editor's belongs to the web view
function Take($name, $inEditor) { foreach ($e in @(Parts)) { try { if (($e.Current.Name -replace '&', '') -eq $name -and ($e.Current.FrameworkId -eq 'Chrome') -eq $inEditor -and $e.Current.ControlType.ProgrammaticName -match 'Button') { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } } catch {} }; $false }
function Say($match) { @(Parts) | ForEach-Object { try { $_.Current.Name } catch {} } | Where-Object { $_ -match $match } | Select-Object -Unique -First 4 | ForEach-Object { ($_ -replace '\s+', ' ').Substring(0, [Math]::Min(420, ($_ -replace '\s+', ' ').Length)) } }
Add-Type -Namespace W -Name U -MemberDefinition '[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t); [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h); [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);'
# the question is a window of the system; "Install and restart" is its highlighted button, so Enter takes it as a person does
function Answer { $h = [W.U]::FindWindow('#32770', 'BioNodulo'); if ($h -eq [IntPtr]::Zero) { return $false }; $null = [W.U]::SetForegroundWindow($h); Start-Sleep -Milliseconds 700; [System.Windows.Forms.SendKeys]::SendWait('{ENTER}'); Start-Sleep 2; -not [W.U]::IsWindow($h) }
$t0 = Get-Date; function S { [int]((Get-Date) - $t0).TotalSeconds }; $file = "$env:APPDATA\com.bionodulo.desktop\backend.json"; $step = 0; $gone = $false; $said = ''; $asked = $false
while ((S) -lt $Max) {
  if ($step -eq 0) { $o = Say "$To"; if ($o) { "$(S) s  OFFER: $($o -join ' / ')"; Shot 'up-1-offer'; if (Take 'Install and restart' $true) { "PRESSED Install and restart in the editor"; $step = 1; Start-Sleep 3 } } }
  elseif ($step -eq 1) { $q = Say "^Install BioNodulo"; if ($q) { if (-not $asked) { "$(S) s  QUESTION: $($q -join ' / ')"; Shot 'up-2-question'; $asked = $true }; if (Answer) { "PRESSED Install and restart in the question"; $step = 2; Start-Sleep 4; Shot 'up-3-download' } } }
  else {
    $n = (Say 'ownload|could not|failed|not installed') -join ' / '; if ($n -and $n -ne $said) { "$(S) s  $n"; $said = $n }
    if (-not (Get-Process bionodulo-desktop -ErrorAction SilentlyContinue)) { if (-not $gone) { "$(S) s  THE APP CLOSED"; $gone = $true; Shot 'up-4-closed' } }
    elseif (Test-Path $file) { try { $j = Get-Content $file | ConvertFrom-Json; if ($j.app_version -eq $To -and (Invoke-RestMethod "$($j.url)/api/health" -TimeoutSec 3).status -eq 'ok') { "$(S) s  BACK IN $($j.app_version) AT $($j.url)"; Start-Sleep 12; Shot 'up-5-back'; exit 0 } } catch {} }
  }
  Start-Sleep 2
}
"NOT UPDATED after $(S) s, step $step; the window says: " + ((Say '.') -join ' / '); Shot 'up-9-end'; exit 1
