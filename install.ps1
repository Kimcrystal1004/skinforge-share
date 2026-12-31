# 스킨포지 편집기 설치. 관리자 권한은 필요 없다.
& {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$zip = if ($env:SKINFORGE_ZIP) { $env:SKINFORGE_ZIP } else { 'https://codeload.github.com/Kimcrystal1004/skinforge-share/zip/refs/heads/main' }
$target = if ($env:SKINFORGE_HOME) { $env:SKINFORGE_HOME } else { Join-Path $env:USERPROFILE 'SkinForge' }
$quiet = [bool]$env:SKINFORGE_YES

Write-Host ''
Write-Host '스킨포지 편집기를 설치할게요.'
Write-Host "  - 설치할 곳: $target"
Write-Host '  - 클로드 앱 설정에 스킨포지 연결을 추가해요. 원래 설정은 그대로 두고 백업해요.'
Write-Host '  - 바탕 화면에 바로가기를 만들어요.'
Write-Host '  - 켤 때마다 새 버전과 새 그리기 요령을 자동으로 받아요.'
if (-not $quiet -and (Read-Host '설치할까요? (Y/N)') -notmatch '^\s*[yYㅛ]') { Write-Host '설치하지 않았어요.'; return }

function Find-Python {
  foreach ($c in @(@('py', '-3'), @('python'))) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    $rest = @($c | Select-Object -Skip 1) + @('-c', 'import sys; print(sys.executable if sys.version_info >= (3, 10) else str())')
    try { $p = & $c[0] $rest 2>$null | Select-Object -Last 1 } catch { $p = $null }
    if ($p -and (Test-Path $p)) { return $p }
  }
  Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
    Where-Object { $_.Directory.Name -match '^Python3(\d\d)' -and [int]$Matches[1] -ge 10 } | Select-Object -Last 1 -ExpandProperty FullName
}
$python = Find-Python
if (-not $python) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { Write-Host '파이썬이 필요해요. https://www.python.org/downloads/ 에서 설치한 뒤 다시 해 주세요.'; return }
  if (-not $quiet -and (Read-Host '파이썬이 없어요. 파이썬 공식 프로그램도 설치할까요? (Y/N)') -notmatch '^\s*[yYㅛ]') { Write-Host '설치하지 않았어요.'; return }
  winget install --id Python.Python.3.12 -e --scope user | Out-Host
  $python = Find-Python
  if (-not $python) { Write-Host '파이썬을 설치하지 못했어요. https://www.python.org/downloads/ 에서 설치한 뒤 다시 해 주세요.'; return }
}

Write-Host '프로그램을 받고 있어요...'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('skinforge-' + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
  Invoke-WebRequest $zip -OutFile "$tmp\a.zip" -UseBasicParsing
  Expand-Archive "$tmp\a.zip" "$tmp\x"
  $from = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
  if (-not (Test-Path "$($from.FullName)\editor\connect.py")) { throw '받은 파일이 올바르지 않아요.' }
  New-Item -ItemType Directory -Force $target | Out-Null
  # 이미 있으면 프로그램만 바꾸고, 만든 스킨이 든 output 은 그대로 둔다
  Copy-Item "$($from.FullName)\*" $target -Recurse -Force
} finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }

Write-Host '필요한 것을 설치하고 있어요. 1~3분쯤 걸려요...'
$venv = Join-Path $env:USERPROFILE '.venvs\skinforge-share'
$run = "$venv\Scripts\python.exe"
if (-not (Test-Path $run)) { & $python -m venv $venv }
& $run -m pip install -q --disable-pip-version-check --prefer-binary -r "$target\requirements-editor.txt"
if ($LASTEXITCODE) { Write-Host '필요한 것을 설치하지 못했어요. 인터넷 연결을 확인하고 다시 해 주세요.'; return }

Push-Location $target
try { & $run -X utf8 -m editor.install } finally { Pop-Location }
$connected = $LASTEXITCODE -eq 0

if (-not $env:SKINFORGE_TEST) {
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) '스킨포지.lnk'))
  $s.TargetPath = "$target\run_editor.bat"; $s.WorkingDirectory = $target; $s.Save()
}
Write-Host ''
Write-Host '설치가 끝났어요!'
if ($connected) {
  Write-Host '1. 클로드 앱을 완전히 껐다 켜세요. (작업 표시줄 오른쪽 아래 클로드 아이콘 우클릭 → 종료)'
  Write-Host '2. 클로드에 이렇게 말해 보세요: 스킨포지로 분홍 단발머리에 교복 입은 스킨 만들어줘'
}
}
