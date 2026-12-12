# Lab 5 — CoAP (`aiocoap`) & Benchmarking Protokol (`tc netem`)

Direktori ini berisi stack 4 kontainer Docker siap-pakai sesuai **Panduan Praktikum Minggu Ke-7**:
- `http-server` (FastAPI TCP `:8000`)
- `mosquitto` (Eclipse Mosquitto Broker TCP `:1883`)
- `coap-server` (`aiocoap` UDP `:5683`, termasuk `/sensor/water`, `/actuator/siren`, dan C6 `/sensor/battery`)
- `lab5_bench_client` (Python + `iproute2` / `tc netem` dengan `NET_ADMIN`)

## Langkah Eksekusi (Pada Perangkat dengan Docker & Docker Compose v2)

### 1. Build & Uji Eksperimen 1 (CoAP Discovery, PUT, Observe, & C6)

```bash
cd lab_minggu_07_coap_benchmark
docker compose up -d --build
docker compose ps

# Resource Discovery (termasuk /sensor/battery untuk C6)
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode discover

# Kendali aktuator siren
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode put --payload ON

# Uji resource C6 /sensor/battery (GET & PUT)
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode get --path /sensor/battery
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode put --path /sensor/battery --payload '{"low_batt_v": 3.5}'
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode get --path /sensor/battery

# Observe RFC 7641 (amati [OBS PUSH] tiap 3 detik, hentikan dengan Ctrl+C)
docker exec -it lab5_bench_client python3 coap_client_demo.py --host coap-server --mode observe
```

### 2. Eksperimen 2 — Benchmarking 3 Skenario (`tc netem`)

```bash
# Skenario A: Baseline (Delay 0 ms, Loss 0%)
docker exec -it lab5_bench_client python3 benchmark_protocols.py \
  --http-host http-server --mqtt-host mosquitto --coap-host coap-server \
  --samples 30 --label "A_baseline_0loss_0ms"

# Skenario B: Seluler Menengah (Delay 100ms +- 20ms, Packet Loss 5%)
docker exec -it lab5_bench_client tc qdisc add dev eth0 root netem delay 100ms 20ms loss 5%
docker exec -it lab5_bench_client python3 benchmark_protocols.py \
  --http-host http-server --mqtt-host mosquitto --coap-host coap-server \
  --samples 30 --label "B_cellular_5loss_100ms"

# Skenario C: Sinyal Buruk (Delay 200ms +- 50ms, Packet Loss 15%)
docker exec -it lab5_bench_client tc qdisc change dev eth0 root netem delay 200ms 50ms loss 15%
docker exec -it lab5_bench_client python3 benchmark_protocols.py \
  --http-host http-server --mqtt-host mosquitto --coap-host coap-server \
  --samples 30 --label "C_poor_15loss_200ms"

# Wajib reset aturan tc netem setelah selesai!
docker exec -it lab5_bench_client tc qdisc del dev eth0 root
```

### 3. Eksperimen 3 — Ekspor CSV & Plotting Grafik

```bash
docker exec -it lab5_bench_client python3 plot_benchmark.py --input benchmark_results.csv --out-dir charts
docker cp lab5_bench_client:/app/benchmark_results.csv ./benchmark_results.csv
docker cp lab5_bench_client:/app/charts ../charts
```

Setelah itu, salin angka dari `benchmark_results.csv` dan log keluaran ke `../docs/laporan-lab05-minggu-07.md`, lalu commit & push ke repositori Git kelompok.
