# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
#
# 4dcitygml - install / launch the building data editing tools (Windows).
#
#   First time (from the city's README, in Command Prompt or PowerShell): the one-line command runs install/citygml.ps1
#   of the install-v1 tag, a bootstrap that fetches this file from the latest hub release (attached
#   to every one as citygml.ps1) and runs it with the same arguments.
#   Afterwards the hub keeps a copy of this file in %USERPROFILE%\Documents\citygml-tools\citygml.ps1 (written
#   when it differs from the version's own; the hub then starts once more through the copy) and the city's Start
#   menu entry the hub registers runs it. The hub and the entry run the copy's text as a scriptblock with -FromCopy
#   (a machine policy on script files does not block that): a start from the file, no download when a version is
#   installed. Running the one-line command again is always safe: it installs the newest release if there is one,
#   then starts the tools.
#
# Steps mirror citygml.sh: decide the city -> the one-line command
# (this script arriving from the network, not from a file) installs the latest release when it
# is newer than what is installed (download verified against GitHub's SHA-256 digest; offline,
# an installed version still starts), while the city's Start menu entry starts the newest installed hub
# of this generation (hub-v1.2.0 or newer) and downloads only when there is none -> hand over to
# the hub (bundled Python and Git travel inside the download); its exit code 75 ("Restart") starts
# the newest installed version again, any other code ends this script with it. Older installations
# (hub-v1.0.x) are never started; the hub moves older version folders to the trash once a newer one serves.
# `citygml.ps1 -FetchLatest` is the hub's "Get it now": it installs the newest release next to
# the running one (same download and digest check) and prints its tag. This file is the one
# place that downloads, verifies and unpacks a release on Windows.
# Test overrides: CITYGML_TOOLS_DIR, CITYGML_RELEASES_JSON, CITYGML_ASSET_FILE; CITYGML_RELEASES_API names
# another release (for example a test build).
param([string]$City = "", [switch]$FetchLatest, [switch]$FromCopy)   # -FromCopy: the hub runs this copy as a scriptblock
$ErrorActionPreference = "Stop"

$toolsRepo = if ($env:CITYGML_TOOLS_REPO) { $env:CITYGML_TOOLS_REPO } else { "4dcitygml/tools" }   # the repository that publishes the releases and this script
$toolsDir = if ($env:CITYGML_TOOLS_DIR) { $env:CITYGML_TOOLS_DIR } else { Join-Path $env:USERPROFILE "Documents\citygml-tools" }
$hubs = Join-Path $toolsDir "citygml-hub"
$releasesApi = if ($env:CITYGML_RELEASES_API) { $env:CITYGML_RELEASES_API } else { "https://api.github.com/repos/$toolsRepo/releases/latest" }

# 1. City: argument, else a practice city by language.
if (-not $City -and -not $FetchLatest) {
  $lang = (Get-Culture).TwoLetterISOLanguageName
  $City = switch ($lang) { "ja" { "4dcitygml/sample-tokyo-station" } "de" { "4dcitygml/sample-munich-station" } default { "4dcitygml/sample-newyork-station" } }
  Write-Host "No city given: connecting to the practice city $City (nothing you do there can break anything)."
}
if (-not $FetchLatest -and $City -notmatch "^[^/]+/[^/]+$") { throw "The city must be given as owner/repo (for example example-owner/example-city)." }

$oneLine = -not $PSCommandPath -and -not $FromCopy   # no file behind this run: the one-line command from the README

$generation = [version]::new(1, 2, 0)   # hub-v1.2.0: the first version with its own update screen

function Get-VersionKey([string]$tag) {
  # scripts/release_tags.py's hub form, anchored (D-5-1: an unanchored test took any suffix)
  if ($tag -match "^hub-v(\d+)\.(\d+)\.(\d+)(-[A-Za-z0-9.-]+)?$") { return [version]::new([int]$Matches[1], [int]$Matches[2], [int]$Matches[3]) }
  return $null
}

function Get-NewestInstalled {
  if (-not (Test-Path $hubs)) { return "" }
  $best = Get-ChildItem $hubs -Directory | Where-Object { (Get-VersionKey $_.Name) -and ((Get-VersionKey $_.Name) -ge $generation) -and (Test-Path (Join-Path $_.FullName "program\hub.py")) } |
    Sort-Object { Get-VersionKey $_.Name } -Descending | Select-Object -First 1
  if ($best) { return $best.Name } else { return "" }
}

function Install-Latest {
  # GitHub's latest release: the hub series is the only one marked latest, a prerelease never is.
  # Every failure is thrown as the finished sentence the person reads (as citygml.sh's install_latest fails).
  try {
    $best = if ($env:CITYGML_RELEASES_JSON) { Get-Content $env:CITYGML_RELEASES_JSON -Raw | ConvertFrom-Json } else { Invoke-RestMethod -UseBasicParsing $releasesApi }
  } catch {
    # GitHub's limit on requests without an account (403/429 with its rate-limit headers) is no connection failure
    $r = $_.Exception.Response; $head = @{}
    foreach ($n in "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After") {
      try { $head[$n] = "$($r.Headers[$n])" } catch {}                                           # Windows PowerShell 5.1
      if (-not $head[$n]) { try { $head[$n] = "$($r.Headers.GetValues($n) | Select-Object -First 1)" } catch {} }   # PowerShell 7
    }
    if ($r -and @(403, 429) -contains [int]$r.StatusCode -and ($head["X-RateLimit-Remaining"] -eq "0" -or $head["Retry-After"])) {
      $when = if ($head["X-RateLimit-Reset"] -match '^\d+$') { "after " + [DateTimeOffset]::FromUnixTimeSeconds([long]$head["X-RateLimit-Reset"]).ToLocalTime().ToString("HH:mm") } else { "later" }
      throw "GitHub limits how often it answers requests without an account. Try again $when."
    }
    throw "Could not reach GitHub to look up the latest version. Check the internet connection and try again."
  }
  if (-not (Get-VersionKey $best.tag_name) -or $best.draft) { throw "The latest release is not a hub-v release." }
  $tag = $best.tag_name
  if (Test-Path (Join-Path $hubs "$tag\program\hub.py")) { return $tag }   # already installed: nothing to download
  $want = "citygml-hub-" + $tag.Substring(4) + "-windows-full.zip"
  $asset = $best.assets | Where-Object { $_.name -eq $want } | Select-Object -First 1
  if (-not $asset) { throw "Asset $want is missing in $tag." }
  if (-not ($asset.digest -like "sha256:*")) { throw "${want}: GitHub published no sha256 digest." }
  $sha = $asset.digest.Substring(7).ToLowerInvariant()
  Write-Host "Downloading the editing tools ($tag) ..."
  $run = [guid]::NewGuid().ToString("N")   # D-5-3: two runs never share a download or a stage
  $tmp = Join-Path $env:TEMP "citygml-hub-$run.zip"
  $stage = Join-Path $env:TEMP "citygml-hub-stage-$run"
  try {   # the download and the stage are removed on every path, a failure included
  if ($env:CITYGML_ASSET_FILE) { Copy-Item $env:CITYGML_ASSET_FILE $tmp -Force } else { curl.exe -fLsS $asset.browser_download_url -o $tmp; if ($LASTEXITCODE -ne 0) { throw "The download of $tag failed. Check the internet connection and try again." } }
  $actual = (Get-FileHash $tmp -Algorithm SHA256).Hash.ToLowerInvariant()
  if ($actual -ne $sha) { throw "The download does not match the SHA-256 GitHub published (expected $sha / actual $actual). Nothing was installed." }
  Expand-Archive -LiteralPath $tmp -DestinationPath $stage -Force
  if (-not (Test-Path (Join-Path $stage "citygml-hub\program\hub.py"))) { throw "The downloaded archive has an unexpected layout." }
  New-Item -ItemType Directory -Force $hubs | Out-Null
  $target = Join-Path $hubs $tag
  if (-not (Test-Path $target)) { Move-Item (Join-Path $stage "citygml-hub") $target }
  } finally { Remove-Item -LiteralPath $tmp, $stage -Recurse -Force -ErrorAction SilentlyContinue }
  return $tag
}

if ($FetchLatest) {
  # a failure: Install-Latest's sentence as the last line on stderr (runtime.fetch_latest_hub shows it), exit 1
  try { $tag = Install-Latest } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
  Write-Output $tag
  exit 0
}

$tag = Get-NewestInstalled
if ($oneLine -or -not $tag) {
  # The one-line command installs the newest release (an update when one is already installed);
  # a launcher run from a file starts what is installed (the hub offers newer versions on its own
  # screen). Without network, an installed version still starts.
  $new = ""; $why = ""
  try { $new = Install-Latest } catch { $why = $_.Exception.Message }
  if ($new) {
    if ($tag -and $new -eq $tag) { Write-Host "The editing tools are up to date ($tag)." }
    if ($tag -and $new -ne $tag) { Write-Host "Updated the editing tools: $new installed next to $tag." }
    $tag = Get-NewestInstalled
  } elseif ($tag) {
    Write-Host $why   # why the check failed (GitHub's limit, offline), as citygml.sh says it
    Write-Host "Could not check for a newer version; starting the installed $tag."
  } else {
    throw $why
  }
}
# 3. Hand over to the hub; its exit code 75 ("Restart") starts the newest installed version again.
while ($true) {
  $app = Join-Path $hubs "$tag\program\hub.py"
  $py = Join-Path $hubs "$tag\program\PythonPortable\python.exe"
  if (-not $tag -or -not (Test-Path $app)) { throw "The latest version could not be installed. Check the internet connection and try again." }
  if (-not (Test-Path $py)) { throw "Bundled Python not found: $py. Delete $hubs\$tag and run this again." }
  $env:CITYGML_UPSTREAM = $City; $env:CITYGML_HUB_TAG = $tag
  & $py $app --city $City   # the city on the command line: how a later start finds this one
  if ($LASTEXITCODE -ne 75) { exit $LASTEXITCODE }
  $tag = Get-NewestInstalled
}
