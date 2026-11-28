param(
    [Parameter(Mandatory = $true)][string]$Src,
    [string]$Job = '',
    [string]$Title = '击杀集锦',
    [int]$Fps = 60,
    [int]$Width = 1280,
    [int]$Height = 960,
    [switch]$SkipScan,
    [switch]$NoRender
)
# ============================================================
# csgo-cut.ps1 —— 把一整个录像文件夹剪成一条击杀集锦
#
#   .\csgo-cut.ps1 -Src "D:\Recordings\Counter-Strike 2" -Title 八次扣扳机
#
# 全程 ffmpeg，不依赖达芬奇：
#   1. 扫描    找出每一处击杀红框（killscan.py，只读帧不写文件）
#   2. 剪辑单  去重、排掉死亡镜头、合并连杀 → spec.json（plan.py / manual_plan.py）
#   3. 出片    从原始素材切 + 拼 + GPU 编码，一条命令完成（ffmpeg_cut.py）
#
# 素材不做中间片、不预先裁切：剪切和拼接在同一个 filter graph 里完成。
# ============================================================
$ErrorActionPreference = 'Stop'
$HERE = $PSScriptRoot
$LIB = Join-Path $HERE 'lib'
$PY = if ($env:CSGO_PYTHON) { $env:CSGO_PYTHON } else { 'python' }
if (-not $env:CSGO_FFMPEG) { $env:CSGO_FFMPEG = 'ffmpeg' }
if (-not $env:CSGO_FFPROBE) { $env:CSGO_FFPROBE = 'ffprobe' }

if (-not (Test-Path $Src)) { Write-Host "素材目录不存在: $Src" -ForegroundColor Red; exit 1 }

if (-not $Job) {
    $tag = (Split-Path $Src -Leaf) -replace '[\\/:*?"<>|]', '_'
    $OUTROOT = & $PY -c "import sys; sys.path.insert(0, r'$HERE'); from lib import util; print(util.out_root())"
    $Job = Join-Path $OUTROOT ("{0}-{1}" -f (Get-Date -Format 'yyyy-MM-dd'), $tag)
}
New-Item -ItemType Directory -Force -Path $Job, (Join-Path $Job 'recon'), (Join-Path $Job 'out') | Out-Null

$t0 = Get-Date
Write-Host "============================================" -ForegroundColor DarkGray
Write-Host " csgo-cut · 击杀集锦" -ForegroundColor White
Write-Host (" 素材: {0}" -f $Src) -ForegroundColor DarkGray
Write-Host (" 任务: {0}" -f (Split-Path $Job -Leaf)) -ForegroundColor DarkGray
Write-Host "============================================" -ForegroundColor DarkGray

if (-not $SkipScan) {
    Write-Host "`n[1/3] 扫描击杀红框" -ForegroundColor Cyan
    & $PY (Join-Path $LIB 'killscan.py') $Src $Job
    if ($LASTEXITCODE -ne 0) { Write-Host "扫描失败" -ForegroundColor Red; exit 1 }
} else {
    Write-Host "`n[1/3] 跳过扫描（沿用已有 killscan.json）" -ForegroundColor DarkGray
}

Write-Host "`n[2/3] 生成剪辑单" -ForegroundColor Cyan
$manual = Join-Path $Job 'recon\kills_manual.json'
if (Test-Path $manual) {
    Write-Host "      使用人工定稿 kills_manual.json" -ForegroundColor DarkGray
    & $PY (Join-Path $LIB 'manual_plan.py') $Job --fps $Fps --width $Width --height $Height --title $Title --originals
} else {
    & $PY (Join-Path $LIB 'plan.py') $Job --fps $Fps --width $Width --height $Height --title $Title
}
if ($LASTEXITCODE -ne 0) { Write-Host "生成剪辑单失败" -ForegroundColor Red; exit 1 }

if ($NoRender) {
    Write-Host "`n剪辑单: $(Join-Path $Job 'spec.json')" -ForegroundColor Green
    Write-Host "未出片（-NoRender）。" -ForegroundColor DarkGray
    exit 0
}

Write-Host "`n[3/3] 切割 + 拼接 + GPU 编码" -ForegroundColor Cyan
& $PY (Join-Path $LIB 'ffmpeg_cut.py') $Job --out ("{0}-{1}p{2}.mp4" -f $Title, $Height, $Fps)
if ($LASTEXITCODE -ne 0) { Write-Host "出片失败" -ForegroundColor Red; exit 1 }

$total = ((Get-Date) - $t0).TotalSeconds
Write-Host ""
Write-Host ("全程 {0:N0} 秒" -f $total) -ForegroundColor Green
Write-Host ("剪辑单 {0}" -f (Join-Path $Job 'spec.json')) -ForegroundColor DarkGray
Get-ChildItem (Join-Path $Job 'out') -Filter *.mp4 | ForEach-Object {
    Write-Host ("成片 {0}  {1:N1} MB" -f $_.FullName, ($_.Length / 1MB)) -ForegroundColor Green
}
