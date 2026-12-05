param(
    [Parameter(Position = 0)]
    [ValidateSet("help", "setup", "install", "lint", "typecheck", "test", "test-unit", "test-e2e", "benchmark", "explainability-report", "clean")]
    [string]$Task = "help",
    [string]$Provider = "mock",
    [switch]$WithEmbeddings,
    [switch]$Headed
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LocalTools = Join-Path $RepoRoot ".local-tools"

# Keep all tool caches, Python 3.12, Poetry, and Playwright browsers local to the repo
$env:UV_CACHE_DIR = Join-Path $LocalTools "uv-cache"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $LocalTools "python"
$env:UV_TOOL_DIR = Join-Path $LocalTools "tools"
$env:UV_TOOL_BIN_DIR = Join-Path $LocalTools "bin"
$env:POETRY_CACHE_DIR = Join-Path $LocalTools "poetry-cache"
$env:POETRY_CONFIG_DIR = Join-Path $LocalTools "poetry-config"
$env:POETRY_DATA_DIR = Join-Path $LocalTools "poetry-data"
$env:POETRY_VIRTUALENVS_IN_PROJECT = "true"
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $LocalTools "playwright-browsers"
$env:KMP_DUPLICATE_LIB_OK = "TRUE"
$env:PATH = "$($env:UV_TOOL_BIN_DIR);$($env:PATH)"

$PoetryExe = Join-Path $env:UV_TOOL_BIN_DIR "poetry.exe"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

function Invoke-Poetry {
    param([string[]]$ArgsList)
    if (Test-Path $PoetryExe) {
        & $PoetryExe @ArgsList
    } else {
        & poetry @ArgsList
    }
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

function Invoke-VenvPython {
    param([string[]]$ArgsList)
    if (-not (Test-Path $VenvPython)) {
        throw "Project venv Python not found at $VenvPython; run setup first."
    }
    & $VenvPython @ArgsList
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

Push-Location $RepoRoot
try {
    switch ($Task) {
        "help" {
            Write-Host "HealTriage-QA Windows Task Runner" -ForegroundColor Cyan
            Write-Host "Usage: .\scripts\tasks.ps1 <task> [-WithEmbeddings] [-Headed] [-Provider mock]"
            Write-Host "Tasks: setup, install, lint, typecheck, test, test-unit, test-e2e, benchmark, explainability-report, clean"
        }
        "setup" {
            New-Item -ItemType Directory -Force -Path $LocalTools | Out-Null
            & uv python install 3.12
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & uv tool install poetry
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            $py312 = Get-ChildItem -Path $env:UV_PYTHON_INSTALL_DIR -Filter "python.exe" -Recurse |
                Where-Object { $_.FullName -notmatch "\\venv\\" } |
                Select-Object -First 1 -ExpandProperty FullName
            if (-not $py312) {
                throw "Local Python 3.12 executable not found under $($env:UV_PYTHON_INSTALL_DIR)"
            }
            Invoke-Poetry @("env", "use", $py312)
            Invoke-Poetry @("install")
            Invoke-VenvPython @("-m", "playwright", "install", "chromium")
        }
        "install" {
            $argsList = @("install")
            if ($WithEmbeddings) {
                $argsList += @("--with", "embeddings")
            }
            Invoke-Poetry $argsList
            Invoke-VenvPython @("-m", "playwright", "install", "chromium")
        }
        "lint" {
            Invoke-VenvPython @("-m", "ruff", "check", "src", "tests", "benchmarks")
            Invoke-VenvPython @("-m", "ruff", "format", "--check", "src", "tests", "benchmarks")
        }
        "typecheck" {
            Invoke-VenvPython @("-m", "mypy", "src")
        }
        "test-unit" {
            Invoke-VenvPython @("-m", "pytest", "-p", "no:langsmith", "tests/unit", "--cov=src/healtriage", "--cov-report=term-missing")
        }
        "test-e2e" {
            $e2eArgs = @("-m", "pytest", "-p", "no:langsmith", "tests/e2e", "--alluredir=allure-results")
            if ($Headed) {
                $e2eArgs += "--headed"
            }
            Invoke-VenvPython $e2eArgs
        }
        "test" {
            Invoke-VenvPython @("-m", "pytest", "-p", "no:langsmith", "tests/unit", "--cov=src/healtriage", "--cov-report=term-missing")
            Invoke-VenvPython @("-m", "pytest", "-p", "no:langsmith", "tests/e2e", "--alluredir=allure-results")
        }
        "benchmark" {
            $env:HEALTRIAGE_LLM_PROVIDER = $Provider
            Invoke-VenvPython @("-m", "benchmarks.run", "--provider", $Provider)
        }
        "explainability-report" {
            Invoke-VenvPython @("-m", "healtriage.reporting.explainability_html")
        }
        "clean" {
            $targets = @(
                ".pytest_cache", ".mypy_cache", ".ruff_cache",
                "allure-results", "allure-report", "test-results",
                "playwright-report", "htmlcov", ".coverage"
            )
            foreach ($item in $targets) {
                if (Test-Path $item) {
                    Remove-Item -Recurse -Force $item
                }
            }
        }
    }
} finally {
    Pop-Location
}
