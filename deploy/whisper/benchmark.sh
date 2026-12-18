#!/usr/bin/env bash
# Misst die Transkriptionsdauer einer Sprachnotiz mit den Modellen small und medium.
#
# Aufruf auf SCM-APP04 (im Ordner mit einer Testaufnahme von ca. 60 Sekunden):
#   ./benchmark.sh notiz-60s.m4a
#
# Das Skript startet einen kurzlebigen Container im Netz des Stacks NICHT; es spricht den
# laufenden Dienst über "docker exec" in einem Container des Stacks an, der curl hat (backend).
# Alternativ WHISPER_URL setzen, wenn der Dienst vom Host aus erreichbar ist.
set -euo pipefail

AUDIO="${1:?Bitte eine Audiodatei angeben (z. B. notiz-60s.m4a)}"
WHISPER_URL="${WHISPER_URL:-http://whisper:8000}"
BACKEND="${BACKEND_CONTAINER:-$(docker ps --format '{{.Names}}' | grep -m1 backend)}"
RUNS="${RUNS:-3}"
MODELS=("Systran/faster-whisper-small" "Systran/faster-whisper-medium")

run() { docker exec -i "$BACKEND" "$@"; }

echo "Backend-Container: $BACKEND"
echo "Whisper-URL:       $WHISPER_URL"
docker cp "$AUDIO" "$BACKEND:/tmp/whisper-bench-audio"

for model in "${MODELS[@]}"; do
	echo
	echo "== $model =="
	echo "Modell laden (einmalig, kann einige Minuten dauern) ..."
	run curl -sS -X POST "$WHISPER_URL/v1/models/$model" >/dev/null
	# erster Aufruf lädt das Modell in den Speicher: nicht mitzählen
	run curl -sS -o /dev/null "$WHISPER_URL/v1/audio/transcriptions" -F "file=@/tmp/whisper-bench-audio" -F "model=$model"
	for i in $(seq 1 "$RUNS"); do
		start=$(date +%s.%N)
		text=$(run curl -sS "$WHISPER_URL/v1/audio/transcriptions" \
			-F "file=@/tmp/whisper-bench-audio" -F "model=$model" -F "response_format=json")
		end=$(date +%s.%N)
		printf "Lauf %s: %.1f s\n" "$i" "$(echo "$end - $start" | bc)"
	done
	echo "Text (letzter Lauf):"
	echo "$text" | head -c 600
	echo
done
run rm -f /tmp/whisper-bench-audio
