<#
 Validates BrokerIQ against a real SQL Server (LocalDB by default).
 Recreates a throwaway DB, applies migrations + reporting views, then runs the test suite against it.
 Usage:  powershell -File scripts\validate_mssql.ps1 [-Server "(localdb)\MSSQLLocalDB"] [-Db BrokerIQ_Validation]
#>
param([string]$Server = "(localdb)\MSSQLLocalDB", [string]$Db = "BrokerIQ_Validation")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if ($Server -like "(localdb)*") { sqllocaldb start ($Server.Split([char]92)[-1]) | Out-Null }
$sql = @("-S", $Server, "-E", "-C", "-b")
sqlcmd @sql -Q "IF DB_ID('$Db') IS NOT NULL BEGIN ALTER DATABASE [$Db] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [$Db]; END; CREATE DATABASE [$Db];"
sqlcmd @sql -d $Db -i "$root\database\migrations\001_initial_schema.sql"
sqlcmd @sql -d $Db -i "$root\database\views\002_reporting_star_schema.sql"
$cs = "DRIVER={ODBC Driver 18 for SQL Server};SERVER=$Server;DATABASE=$Db;Trusted_Connection=yes;TrustServerCertificate=yes"
$env:TEST_DATABASE_URL = "mssql+pyodbc:///?odbc_connect=" + [uri]::EscapeDataString($cs)
& "$root\.venv\Scripts\python" -m pytest "$root\tests" -q -p no:warnings
if ($LASTEXITCODE -ne 0) { throw "tests failed on SQL Server" }
# Smoke-test every reporting view returns rows or at least executes
$views = sqlcmd @sql -d $Db -h -1 -W -Q "SET NOCOUNT ON; SELECT name FROM sys.views WHERE schema_id = SCHEMA_ID('rpt') ORDER BY name"
foreach ($v in $views) { if ($v) { $n = sqlcmd @sql -d $Db -h -1 -W -Q "SET NOCOUNT ON; SELECT COUNT(*) FROM rpt.$v"; "{0,-24} {1,8} rows" -f $v, $n } }
