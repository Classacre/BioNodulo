# ui.ps1 <shots folder>   goes through the installed app's setup by pressing its real buttons, says every change of the page, ends when the backend answers
param($Shots, $Url = '', $Prefix = 'setup', $Then = '', $Max = 1500, $Buttons = 'Install & Continue;Launch BioNodulo;Continue')
$ErrorActionPreference = 'Continue'; Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing; New-Item -ItemType Directory -Force $Shots | Out-Null
$A = [System.Windows.Automation.AutomationElement]; $T = [System.Windows.Automation.TreeScope]
function Shot($n) { $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $m = New-Object System.Drawing.Bitmap $b.Width, $b.Height; [System.Drawing.Graphics]::FromImage($m).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); $m.Save("$Shots\$n.png") }
function Win { $p = Get-Process bionodulo-desktop -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -First 1; if ($p) { $A::FromHandle($p.MainWindowHandle) } }
function Names($w) { $w.FindAll($T::Descendants, [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { try { if ($_.Current.Name -and $_.Current.ControlType.ProgrammaticName -match 'Text|Button') { $_.Current.Name } } catch {} } }
function Press($w, $name) { $c = New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $name); $e = $w.FindFirst($T::Descendants, $c); if ($e) { try { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "PRESSED $name"; $true } catch { "could not press $name" } } }
$t0 = Get-Date; $file = "$env:APPDATA\com.bionodulo.desktop\backend.json"; $last = ''; $pressed = @{}; $n = 0
while (((Get-Date) - $t0).TotalSeconds -lt $Max) {
  $s = [int]((Get-Date) - $t0).TotalSeconds; $there = if ($Url) { try { (Invoke-WebRequest "$Url/api/health" -TimeoutSec 2 -SkipHttpErrorCheck).StatusCode -eq 200 } catch { $false } } else { Test-Path $file }; if ($there) { "$s s  THE BACKEND IS THERE"; break }
  $w = Win; if (-not $w) { Start-Sleep 2; continue }
  $all = @(Names $w | Where-Object { $_ -notmatch '^(Minimi[sz]e|Maximi[sz]e|Close|Restore|System)$' } | Select-Object -Unique); $say = (($all | Select-Object -First 9) -join ' / '); if ($say.Length -gt 330) { $say = $say.Substring(0, 330) }
  $key = $say -replace '\d+(\.\d+)?', '#'; if ($key -ne $last) { "$s s  $say"; $last = $key; if ($n -lt 14) { $n++; Shot ("$Prefix-{0:d2}" -f $n) } }
  foreach ($b in $Buttons -split ';') { if ($all -contains $b -and $pressed[$b] -lt 3) { $pressed[$b]++; Press $w $b | Where-Object { $_ -is [string] }; Start-Sleep 3; break } }
  Start-Sleep 3
}
Start-Sleep 15; Shot "$Prefix-editor"
foreach ($want in ($Then -split ';' | Where-Object { $_ })) {
  $w = Win; $e = $w.FindAll($T::Descendants, [System.Windows.Automation.Condition]::TrueCondition) | Where-Object { try { $_.Current.Name -match $want -and $_.Current.ControlType.ProgrammaticName -match 'Button|ListItem|MenuItem|TabItem' } catch { $false } } | Select-Object -First 1
  if ($e) { "FOUND $($e.Current.Name.Substring(0, [Math]::Min(80, $e.Current.Name.Length)))"; try { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() } catch { "not pressable" } } else { "NOT FOUND $want among: " + ((Names $w | Select-Object -Unique -First 60) -join ' / ') }
  Start-Sleep 5; Shot ("$Prefix-then-" + ($want -replace '\W', ''))
}
