$REPO = "D:\Claude_projects\Claude_parser"
$PAT  = (Get-Content "$REPO\secrets-local.txt" | Select-String "PAT-токен.*: (ghp_\S+)").Matches[0].Groups[1].Value

# Mask sensitive data check before commit
$files = Get-ChildItem "$REPO\appscript\*.gs", "$REPO\*.py", "$REPO\*.md" -ErrorAction SilentlyContinue
$leaked = $files | Select-String -Pattern "158\.160\.12\." -SimpleMatch
if ($leaked) {
    Write-Host "WARNING: real VPS IP found in:"
    $leaked | ForEach-Object { Write-Host "  $($_.Filename):$($_.LineNumber)" }
    Write-Host "Commit NOT made."
    exit 1
}

$date = Get-Date -Format "yyyy-MM-dd HH:mm"
git -C $REPO add -A
git -C $REPO commit -m "sync $date"

$remote = "https://${PAT}@github.com/dechadecha/cian-parser.git"
$pushOutput = git -C $REPO push $remote main 2>&1 | Out-String
if ($pushOutput -match '->' -or $pushOutput -match 'up-to-date' -or $pushOutput -match 'up to date') {
    # Обновляем локальную метку origin/main (push на голый URL её не трогает)
    git -C $REPO fetch $remote "main:refs/remotes/origin/main" 2>&1 | Out-Null
    Write-Host "Done: pushed $date"
} else {
    Write-Host "ERROR push:"
    Write-Host $pushOutput
    exit 1
}
