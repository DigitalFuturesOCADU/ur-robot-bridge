# URSim kit for Windows. Starts Universal Robots' simulator in Docker, ready for
# UR Robot Bridge. Needs only Docker Desktop. Run it through ursim.cmd:
#
#   .\ursim up       start URSim, set it up, and point the app at it
#   .\ursim home     move the tool back to the middle of the box
#   .\ursim unstop   clear a protective stop
#   .\ursim status   is URSim running, and what is it doing?
#   .\ursim logs     URSim's own log, when it will not start
#   .\ursim down     stop URSim, and put the app back on the fake robot
#
# URSim's files are kept in Documents\ur-robot-bridge\ursim, so the safety
# confirmation is done once. Every port is open to this computer only.
#
# The Robotiq gripper's URCap is Robotiq's software, and their licence does not
# let anyone else hand it out. So the kit downloads it from Robotiq, once.

param([string]$Command = "")

# Native commands write to stderr in normal use, which Windows PowerShell 5.1
# turns into errors under "Stop". Exit codes are checked by hand instead.
$ErrorActionPreference = "Continue"

$Image = "universalrobots/ursim_e-series:5.26"
$Name = "ursim"
$Model = "UR10"
$Ports = @("6080", "29999", "30001-30004")
$Pendant = "http://localhost:6080/vnc.html?autoconnect=true&resize=scale"
$UrcapZip = "UCG-3.48.0.zip"
$UrcapUrl = "https://blog.robotiq.com/hubfs/support-files/$UrcapZip"
$UrcapSha256 = "7afaabb20728c0cf63d3f906da4e19e9d149e46aa89b7a5118e09a5c21cb836c"

$Kit = $PSScriptRoot
if ($env:URSIM_DATA) { $Data = $env:URSIM_DATA }
else { $Data = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "ur-robot-bridge\ursim" }
$Settings = Join-Path $env:APPDATA "ur-robot-bridge"
$AppConfig = Join-Path $Settings "arm.toml"
$Mark = "# Written by the URSim kit."

function Fail([string]$Text) {
  Write-Host ""
  Write-Host $Text
  exit 1
}

function Need-Docker {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "Docker was not found. Install Docker Desktop from docker.com, open it once, then run this again."
  }
  docker info *> $null
  if ($LASTEXITCODE -ne 0) {
    Fail "Docker Desktop is not running. Open it, wait until it says it is running, then run this again."
  }
}

function State {
  $s = docker inspect -f "{{.State.Status}}" $Name 2> $null
  if ($LASTEXITCODE -ne 0) { return "" }
  return "$s".Trim()
}

function Helper {
  # Out-Host prints the helper's lines as they come. Without it they would
  # become the function's return value.
  docker exec $Name python3 -u /kit/ursim_helper.py @args | Out-Host
  return $LASTEXITCODE
}

function Copy-Kit {
  $dest = Join-Path $Data "kit"
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  Copy-Item (Join-Path $Kit "ursim_helper.py"), (Join-Path $Kit "ursim_gripper.py"), (Join-Path $Kit "arm.toml") $dest -Force
}

function First-File([string]$Pattern) {
  # The first file in the urcaps folder matching a pattern, or nothing.
  return Get-ChildItem -Path (Join-Path $Data "urcaps") -Filter $Pattern -File -ErrorAction SilentlyContinue |
    Select-Object -First 1
}

function No-Urcap([string]$Text) {
  Write-Host $Text
  Write-Host "URSim will start without the gripper. To add it by hand:"
  Write-Host "  1. Go to robotiq.com/support, choose the 2F-85 and 2F-140 gripper, then Universal Robots,"
  Write-Host "     and download the gripper software, $UrcapZip."
  Write-Host "  2. Put the zip, as it is, in $(Join-Path $Data 'urcaps')"
  Write-Host "  3. Run: .\ursim down, then .\ursim up"
}

function Get-Urcap {
  # Robotiq's gripper URCap, as the .jar URSim loads.
  $dir = Join-Path $Data "urcaps"
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  if (First-File "*.jar") { return }
  $urcap = First-File "*.urcap"
  if (-not $urcap) {
    $zip = First-File "UCG-*.zip"
    $downloaded = $false
    if (-not $zip) {
      Write-Host "Downloading the Robotiq gripper's URCap from Robotiq. It is 28 MB and happens once."
      Write-Host "It is Robotiq's software, under Robotiq's licence."
      $target = Join-Path $dir $UrcapZip
      $part = "$target.part"
      try {
        $ProgressPreference = "SilentlyContinue"  # the progress bar makes Windows PowerShell 5.1 very slow
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $UrcapUrl -OutFile $part
      } catch {
        Remove-Item $part -ErrorAction SilentlyContinue
        No-Urcap "The download did not finish."
        return
      }
      if ((Get-FileHash -Algorithm SHA256 $part).Hash.ToLower() -ne $UrcapSha256) {
        Remove-Item $part
        No-Urcap "Robotiq's file is not the one this kit was tested with, so it was not used."
        return
      }
      Move-Item $part $target -Force
      $zip = Get-Item $target
      $downloaded = $true
    }
    try {
      $unzipped = Join-Path $dir "unzipped"
      Expand-Archive -Path $zip.FullName -DestinationPath $unzipped -Force
      Get-ChildItem -Path $unzipped -Filter "*.urcap" -File -Recurse | Copy-Item -Destination $dir -Force
      Remove-Item $unzipped -Recurse -Force
    } catch {
      No-Urcap "Could not open $($zip.FullName)."
      return
    }
    $urcap = First-File "*.urcap"
    if (-not $urcap) {
      No-Urcap "There is no URCap in $($zip.FullName)."
      return
    }
    if ($downloaded) { Remove-Item $zip.FullName }
    # URSim loads .jar files.
    Move-Item $urcap.FullName (Join-Path $dir ($urcap.BaseName + ".jar")) -Force
  } else {
    Copy-Item $urcap.FullName (Join-Path $dir ($urcap.BaseName + ".jar")) -Force
  }
  Write-Host "The gripper's URCap is ready: $($urcap.Name)"
}

function Start-Gripper {
  # The stand-in gripper, when the URCap is there to talk to it.
  if (-not (First-File "*.jar")) { return }
  docker exec -d $Name python3 /kit/ursim_gripper.py | Out-Null
}

function Seed {
  $programs = Join-Path $Data "programs"
  if (Test-Path (Join-Path $programs "default.installation")) { return }
  Write-Host "Copying URSim's default settings (first time only)"
  New-Item -ItemType Directory -Force -Path $programs | Out-Null
  docker rm -f "$Name-seed" *> $null
  docker create --name "$Name-seed" --platform linux/amd64 -e "ROBOT_MODEL=$Model" $Image | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "Could not prepare URSim. Is there room on the disk?" }
  docker cp "$Name-seed:/ursim/programs.$Model/." $programs | Out-Null
  docker rm -f "$Name-seed" *> $null
}

function Start-URSim {
  $a = @("run", "-d", "--name", $Name, "--platform", "linux/amd64", "-e", "ROBOT_MODEL=$Model",
         "-v", "$(Join-Path $Data 'programs'):/ursim/programs.$Model",
         "-v", "$(Join-Path $Data 'kit'):/kit:ro",
         "-v", "$(Join-Path $Data 'urcaps'):/urcaps:ro")
  foreach ($p in $Ports) { $a += @("-p", "127.0.0.1:${p}:${p}") }
  docker @a $Image | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "URSim did not start. Another program may be using its ports. Try: .\ursim down" }
}

function Is-Ours {
  if (-not (Test-Path $AppConfig)) { return $false }
  $first = Get-Content $AppConfig -TotalCount 1
  return "$first".StartsWith($Mark)
}

function Point-App-At-URSim {
  New-Item -ItemType Directory -Force -Path $Settings | Out-Null
  if ((Test-Path $AppConfig) -and -not (Is-Ours)) {
    Write-Host "UR Robot Bridge already has an arm config at $AppConfig, so it was left alone."
    Write-Host "This laptop may be set up for a real arm. Ask an instructor before changing it."
    return
  }
  Copy-Item (Join-Path $Kit "arm.toml") $AppConfig -Force
  Write-Host "UR Robot Bridge will drive URSim the next time it opens"
}

function Put-App-Back {
  if (Is-Ours) {
    Remove-Item $AppConfig
    Write-Host "UR Robot Bridge is back on the fake robot"
  }
}

function Up {
  Need-Docker
  Copy-Kit
  if ((State) -eq "running") {
    Write-Host "URSim is already running"
  } else {
    docker rm -f $Name *> $null
    docker image inspect $Image *> $null
    if ($LASTEXITCODE -ne 0) {
      Write-Host "Downloading URSim. This is about 3 GB and happens once."
      docker pull --platform linux/amd64 $Image
      if ($LASTEXITCODE -ne 0) { Fail "The download did not finish. Check the internet connection and run this again." }
    }
    Seed
    Get-Urcap
    Start-URSim
    Write-Host "Starting URSim. This takes a minute or two, longer the first time."
  }
  Start-Gripper
  for ($i = 0; $i -lt 120; $i++) {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://localhost:6080/vnc.html" | Out-Null; break }
    catch { Start-Sleep -Seconds 2 }
  }
  Write-Host "The pendant opens in your browser: $Pendant"
  if (-not $env:URSIM_NO_BROWSER) { Start-Process $Pendant }
  if ((Helper setup /kit/arm.toml) -ne 0) { exit 1 }
  Point-App-At-URSim
  Write-Host ""
  Write-Host "URSim is ready. Open UR Robot Bridge, and it drives URSim."
  Write-Host "When you are done: .\ursim down"
}

function Down {
  Need-Docker
  if (State) {
    docker exec $Name python3 -c "import socket; s=socket.create_connection(('127.0.0.1',29999),3); s.recv(200); s.sendall(b'power off\n'); s.recv(200)" *> $null
    docker rm -f $Name | Out-Null
    Write-Host "URSim stopped"
  } else {
    Write-Host "URSim is not running"
  }
  Put-App-Back
}

function Running-Or-Fail {
  Need-Docker
  if ((State) -ne "running") { Fail "URSim is not running. Start it with: .\ursim up" }
}

switch ($Command) {
  "up" { Up }
  "down" { Down }
  "home" { Running-Or-Fail; exit (Helper home /kit/arm.toml) }
  "unstop" { Running-Or-Fail; exit (Helper unstop) }
  "status" {
    Need-Docker
    $s = State
    if ($s) { Write-Host "URSim: $s" } else { Write-Host "URSim: not started" }
    if ($s -eq "running") { Helper status | Out-Null }
    if (Is-Ours) { Write-Host "UR Robot Bridge: drives URSim" }
    elseif (Test-Path $AppConfig) { Write-Host "UR Robot Bridge: has its own arm config" }
    else { Write-Host "UR Robot Bridge: fake robot" }
  }
  "logs" { Need-Docker; docker logs --tail 60 $Name }
  default {
    Get-Content $PSCommandPath -TotalCount 12 | Select-Object -Skip 3 | ForEach-Object { $_ -replace '^# ?', '' }
    exit 1
  }
}
