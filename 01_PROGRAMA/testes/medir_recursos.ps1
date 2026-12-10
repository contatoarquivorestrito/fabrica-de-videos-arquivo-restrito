# Amostra CPU/RAM dos processos Python (por script) e GPU/VRAM a cada 1 s.
# Somente leitura. Uso: powershell -File testes\medir_recursos.ps1 -Segundos 120 -Saida resultados\recursos.csv
param([int]$Segundos = 120, [string]$Saida = "recursos.csv")
$nucleos = [Environment]::ProcessorCount
$anterior = @{}
$linhas = New-Object System.Collections.Generic.List[string]
$linhas.Add("t;processo;pid;cpu_pct;ram_mb;gpu_pct;vram_mb")
$inicio = Get-Date
for ($i = 0; $i -lt $Segundos; $i++) {
    $agora = Get-Date
    $gpu = (& nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits) -split ","
    $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        $nome = "python"
        if ($p.CommandLine -match "([\w_]+\.py)") { $nome = $Matches[1] }
        $proc = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
        if ($null -eq $proc) { continue }
        $cpu = $proc.TotalProcessorTime.TotalSeconds
        $pct = ""
        if ($anterior.ContainsKey($p.ProcessId)) {
            $d = $cpu - $anterior[$p.ProcessId][0]
            $dt = ($agora - $anterior[$p.ProcessId][1]).TotalSeconds
            if ($dt -gt 0) { $pct = [math]::Round(100 * $d / $dt / $nucleos, 1) }
        }
        $anterior[$p.ProcessId] = @($cpu, $agora)
        $t = [math]::Round(($agora - $inicio).TotalSeconds, 1)
        $linhas.Add("$t;$nome;$($p.ProcessId);$pct;$([math]::Round($proc.WorkingSet64 / 1MB, 0));$($gpu[0].Trim());$($gpu[1].Trim())")
    }
    Start-Sleep -Milliseconds 1000
}
$linhas | Set-Content -Path $Saida -Encoding utf8
