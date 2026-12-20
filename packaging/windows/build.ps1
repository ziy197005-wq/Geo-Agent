#Requires -Version 7.3
# Run from the repository root after activating GroRAG.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:CARGO_BUILD_JOBS = '1'
$env:RAYON_NUM_THREADS = '1'
$env:NODE_OPTIONS = '--max-old-space-size=768'
$env:PYTHONNOUSERSITE = '1'
function Assert-ResourceBudget {
    $free = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory
    $load = (Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
    if ($free -lt 3145728 -or $load -gt 75) {
        throw "资源不足，请等待可用内存达到 3 GiB 且 CPU 负载降低后重试"
    }
}
if ($env:CONDA_DEFAULT_ENV -ne 'GroRAG') { throw 'Activate GroRAG first' }
if (!$env:CARGO_TARGET_DIR) {
    $env:CARGO_TARGET_DIR = Join-Path $PWD 'apps/desktop/src-tauri/target/rc3'
} elseif (![IO.Path]::IsPathFullyQualified($env:CARGO_TARGET_DIR)) {
    throw 'CARGO_TARGET_DIR must be absolute'
}
Assert-ResourceBudget
python -I -m unittest discover -s services/backend -v
python -I packaging/windows/prepare.py
$env:GEORAG_TEST_EXE = (Resolve-Path apps/desktop/src-tauri/binaries/georag-api-x86_64-pc-windows-msvc.exe).Path
try {
    python -I -m unittest discover -s services/backend -v
} finally {
    Remove-Item Env:GEORAG_TEST_EXE
}
Push-Location apps/desktop
try {
    Assert-ResourceBudget
    npm.cmd run build
    Assert-ResourceBudget
    cargo fmt --manifest-path src-tauri/Cargo.toml --check
    cargo test --manifest-path src-tauri/Cargo.toml --release --locked
    Assert-ResourceBudget
    cargo build --manifest-path src-tauri/Cargo.toml --release --locked
    Assert-ResourceBudget
    $env:GEORAG_LIBRARY_TEST = '1'
    $env:GEORAG_TEST_EXE = (Resolve-Path (Join-Path $env:CARGO_TARGET_DIR 'release/georag-api.exe')).Path
    if ((Get-FileHash $env:GEORAG_TEST_EXE).Hash -ne
        (Get-FileHash src-tauri/binaries/georag-api-x86_64-pc-windows-msvc.exe).Hash) {
        throw 'Backend executable mismatch'
    }
    try {
        python -I -m unittest discover -s ../../services/backend -p test_server.py -v
    } finally {
        Remove-Item Env:GEORAG_TEST_EXE
        Remove-Item Env:GEORAG_LIBRARY_TEST
    }
    Assert-ResourceBudget
    npm.cmd run tauri -- bundle --bundles nsis
} finally {
    Pop-Location
}
