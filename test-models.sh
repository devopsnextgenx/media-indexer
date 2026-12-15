#!/bin/bash
# Usage: ./test_llm.sh <IP_ADDRESS> [PORT]
# Examples:
#   ./test_llm.sh 192.168.12.222          # Ollama on default port 11434
#   ./test_llm.sh 192.168.12.199          # Another Ollama endpoint
#   ./test_llm.sh 192.168.12.211 9874     # llama.cpp on port 9874

IP="${1}"
PORT="${2:-11434}"   # Default to Ollama port

if [ -z "$IP" ]; then
    echo "Usage: $0 <IP_ADDRESS> [PORT]"
    echo "  Port defaults to 11434 (Ollama). Use 9874 for llama.cpp."
    exit 1
fi

# The exact prompt from llm_parser.py, with the title from your log
PROMPT='Extract entity metadata from this YouTube video title string:
"Cher Lloyd - With Ur Love ft. Mike Posner.mp4"

Rules:
1. '"'"'song_title'"'"': Primary track or song name.
2. '"'"'movie_or_album'"'"': The movie or album name if explicitly present.
3. '"'"'artists'"'"': Put ALL singers, actors, dancers, and composers into this single array.
4. CRITICAL: Do NOT place the movie/album title inside the '"'"'artists'"'"' list.'

echo "=========================================="
echo "Testing endpoint: http://${IP}:${PORT}"
echo "=========================================="

# Determine provider type based on port (heuristic)
if [ "$PORT" = "11434" ]; then
    # Ollama native API
    echo ">>> Using Ollama /api/chat (native)"
    curl -s -X POST "http://${IP}:${PORT}/api/chat" \
        -H "Content-Type: application/json" \
        -d '{
            "model": "gemma4:e2b",
            "messages": [{"role": "user", "content": '"$(printf '%s' "$PROMPT" | jq -Rs .)"'}],
            "stream": false,
            "format": {
                "type": "object",
                "properties": {
                    "song_title": {"type": "string"},
                    "movie_or_album": {"type": ["string", "null"]},
                    "artists": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["song_title", "artists"]
            },
            "options": {"temperature": 0}
        }' | jq .
else
    # Assume llama.cpp OpenAI-compatible endpoint
    echo ">>> Using llama.cpp /v1/chat/completions (OpenAI-compatible)"
    curl -s -X POST "http://${IP}:${PORT}/v1/chat/completions" \
        -H "Content-Type: application/json" \
        -d '{
            "model": "qwen3.6-35b-a3b-ud-q3_k_m",
            "messages": [{"role": "user", "content": '"$(printf '%s' "$PROMPT" | jq -Rs .)"'}],
            "stream": false,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "TrackMetadata",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "song_title": {"type": "string"},
                            "movie_or_album": {"type": ["string", "null"]},
                            "artists": {"type": "array", "items": {"type": "string"}}
                        },
                        "required": ["song_title", "artists"]
                    }
                }
            },
            "temperature": 0
        }' | jq .
fi
