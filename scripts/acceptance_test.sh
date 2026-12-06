#!/usr/bin/env bash
# Acceptance tests for the packaged app (run after scripts/install_app.sh).
# Drives /Applications/proto_1.app like a user would and checks the backend behind it.
# Creates one test task and test chats, and deletes them again at the end.
set -uo pipefail
APP="${1:-/Applications/proto_1.app}"
DATA="$HOME/Library/Application Support/sudoAI"
LOCK="$DATA/backend.lock.json"
PASS=0; FAIL=0
ok()   { echo "  ✅ $1"; PASS=$((PASS+1)); }
bad()  { echo "  ❌ $1"; FAIL=$((FAIL+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
lock() { python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['$1'])" "$LOCK" 2>/dev/null; }
api()  { curl -s -m 300 -H "Authorization: Bearer $(lock token)" -H 'content-type: application/json' \
              -X "$1" "127.0.0.1:$(lock port)/api$2" ${3:+-d "$3"}; }
backend_procs() { pgrep -f "proto_1.app/Contents/Resources/backend/proto_1-backend" | wc -l | tr -d ' '; }
app_procs() { pgrep -f "proto_1.app/Contents/MacOS/proto_1" | wc -l | tr -d ' '; }
wait_ready() {
  for _ in $(seq 1 120); do
    [[ -f "$LOCK" ]] && curl -sf -m 2 "127.0.0.1:$(lock port)/health" >/dev/null && \
      [[ "$(api GET /settings | head -c 5)" == '{"ai"' ]] && return 0
    sleep 0.5
  done
  return 1
}
quit_app() {
  osascript -e 'tell application id "local.sudoai.PersonalAssistant" to quit' >/dev/null 2>&1
  for _ in $(seq 1 60); do [[ "$(app_procs)$(backend_procs)" == "00" ]] && return 0; sleep 0.25; done
  return 1
}
chat() {  # chat <conversation id> <message> -> prints the SSE stream
  api POST "/conversations/$1/messages" "$(python3 -c 'import json,sys;print(json.dumps({"content":sys.argv[1]}))' "$2")"
}

echo "== Acceptance tests: $APP"
quit_app >/dev/null
[[ -d "$APP" ]] || { echo "App not found at $APP"; exit 1; }

echo "1/2/8/9. Launch from $(dirname "$APP") without starting Python; backend starts automatically"
pgrep -fl "uvicorn|run_backend" >/dev/null && echo "  (note: a development backend is running too)"
open "$APP"
check "backend became ready" "wait_ready"
check "health reports proto_1" "curl -s 127.0.0.1:$(lock port)/health | grep -q '\"app\":\"proto_1\"'"
check "backend is the bundled executable inside the app (no system Python)" "[[ $(backend_procs) == 1 ]]"
check "data stored in Application Support" "[[ -f '$DATA/sudoai.db' ]]"
check "lock file is private (0600)" "[[ $(stat -f %Lp "$LOCK") == 600 ]]"
check "API rejects requests without the app's token" "[[ $(curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:$(lock port)/api/tasks) == 401 ]]"
check "reminder scanner running" "api GET /notifications/unread_count | grep -q count"

echo "3. AI chat works (Ollama: $(api GET /ai/status | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["model"], "reachable" if d["reachable"] else "NOT reachable")'))"
CONV=$(api POST /conversations '{"title":"Acceptance test"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
OUT=$(chat "$CONV" "Reply with one short sentence: what is 2 + 2?")
check "streamed a reply" "echo '$OUT' | grep -q '\"type\": \"delta\"' && echo '$OUT' | grep -q '\"type\": \"done\"'"
OUT2=$(chat "$CONV" "List the titles of my open tasks. Use your tools.")  # titles are not in the snapshot: needs a tool
check "assistant used a tool to read data" "echo '$OUT2' | grep -q '\"type\": \"tool\"'"

echo "10. Calendar works without Google (and explains how to connect)"
check "calendar status responds" "api GET /calendar/status | grep -q '\"connected\"'"
check "free-time search works on local data" "api GET '/calendar/availability?start_date=$(date -v+1d +%Y-%m-%d)&end_date=$(date -v+3d +%Y-%m-%d)&duration=60' | grep -q slots"
if api GET /google/status | grep -q '"client_configured":false'; then
  check "connecting without a client file gives a clear message" "api POST /google/connect | grep -q 'Import your Google client file'"
else
  check "Google client configured: status responds" "api GET /google/status | grep -q '\"connected\"'"
fi
check "week overview responds" "api GET /calendar/week-overview | grep -q workload"

echo "5. Create data that must survive a restart"
TASK=$(api POST /tasks '{"title":"Acceptance test task (safe to delete)"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
check "task created" "[[ -n '$TASK' ]]"

echo "7. Quit: no leftover processes"
check "app quit cleanly" "quit_app"
check "no backend process left" "[[ $(backend_procs) == 0 ]]"
check "lock file removed" "[[ ! -f '$LOCK' ]]"
grep -q "Backend stopped cleanly" "$DATA/logs/backend.log" && ok "backend shut down gracefully" || bad "backend shut down gracefully"

echo "4/5. Reopen: everything persisted"
open "$APP"
check "reopened and ready" "wait_ready"
check "task still there" "api GET /tasks | grep -q 'Acceptance test task'"
check "conversation and messages still there" "api GET /conversations/$CONV | grep -q '2 + 2'"

echo "6. Ollama connection failure is handled"
ORIG=$(api GET /settings | python3 -c 'import sys,json;print(json.load(sys.stdin)["ai"]["ollama_url"])')
api PATCH /settings/ai '{"ollama_url":"http://127.0.0.1:11999"}' >/dev/null
check "status reports Ollama unreachable with help text" "api GET /ai/status | grep -q 'ollama.com/download'"
check "chat returns a readable error instead of hanging" "chat $CONV 'hello' | grep -q 'isn.t reachable'"
api PATCH /settings/ai "{\"ollama_url\":\"$ORIG\"}" >/dev/null
check "status recovers after restoring the URL" "api GET /ai/status | grep -q '\"reachable\":true'"

echo "7b. App crash: backend exits by itself"
APID=$(pgrep -f "proto_1.app/Contents/MacOS/proto_1" | head -1)
api DELETE "/tasks/$TASK" >/dev/null; api DELETE "/conversations/$CONV" >/dev/null   # clean up first
kill -9 "$APID"
for _ in $(seq 1 40); do [[ $(backend_procs) == 0 ]] && break; sleep 0.25; done
check "orphaned backend shut itself down" "[[ $(backend_procs) == 0 ]]"

echo "Relaunch for normal use"
rm -f "$LOCK"; open "$APP"; wait_ready >/dev/null && ok "app running again" || bad "app running again"
check "test data cleaned up" "! api GET /tasks | grep -q 'Acceptance test task'"

echo "== $PASS passed, $FAIL failed"
[[ $FAIL == 0 ]]
