$ErrorActionPreference = 'Stop'
$p = 'C:\Users\game-netease\lobsterai\project\fundflow\data.json'
$d = Get-Content -Raw -Encoding UTF8 $p | ConvertFrom-Json
"### META"
$d.meta | ConvertTo-Json -Depth 6 -Compress
"### TOP-LEVEL KEYS"
($d.PSObject.Properties.Name -join ', ')
"### TODAY"
$d.today | ConvertTo-Json -Depth 6 -Compress
"### HISTORY"
$d.history | ConvertTo-Json -Depth 6 -Compress
"### SENTIMENT"
$d.sentiment | ConvertTo-Json -Depth 6 -Compress
