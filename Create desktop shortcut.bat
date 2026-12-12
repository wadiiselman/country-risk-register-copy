@echo off
rem ---------------------------------------------------------------------------
rem  Run ONCE on a new computer: puts a "Country Risk Dashboard" icon on the
rem  desktop that opens the dashboard with a double-click. Safe to run again -
rem  it just replaces the icon. Uses this file's own folder, so it points at
rem  wherever the project was copied.
rem ---------------------------------------------------------------------------
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$folder = (Get-Location).Path;" ^
  "$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Country Risk Dashboard.lnk';" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link);" ^
  "$s.TargetPath = Join-Path $folder 'Start Risk Dashboard.bat';" ^
  "$s.WorkingDirectory = $folder;" ^
  "$s.IconLocation = (Join-Path $folder 'assets\dashboard.ico') + ',0';" ^
  "$s.Description = 'Open the Country Risk Dashboard';" ^
  "$s.Save();" ^
  "Write-Host ('Created: ' + $link)"
echo.
echo  Done. Double-click "Country Risk Dashboard" on the desktop to open it.
echo.
pause
