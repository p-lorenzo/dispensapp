#!/usr/bin/env bash
# Seed a running dev instance with demo recipes, a planned week and recurring items.
# Usage: scripts/seed-demo.sh [base_url] [username] [password]
set -euo pipefail
B=${1:-http://127.0.0.1:8000}
USER_NAME=${2:-lorenzo}
PASS=${3:-password123}
J=$(mktemp)
trap 'rm -f "$J"' EXIT

curl -sf -c "$J" -H 'Content-Type: application/json' \
  -d "{\"username\":\"$USER_NAME\",\"password\":\"$PASS\"}" "$B/api/auth/login" >/dev/null

post() { curl -sf -o /dev/null -b "$J" -H 'Content-Type: application/json' -d "$2" "$B$1" || echo "skip $1"; }

post /api/recipes '{"title":"Hummus di ceci","source_type":"tiktok","source_url":"https://www.tiktok.com/@demo/video/1","servings":4,"prep_minutes":15,"tags":["legumi","veloce"],"steps_md":"1. Frulla i ceci con tahina e limone.\n2. Aggiungi acqua fino alla cremosità.\n3. Servi con **paprika** e olio.","ingredients":[{"name":"ceci","qty":400,"unit":"g","aisle":"Legumi e conserve"},{"name":"tahina","qty":2,"unit":"cucchiai","aisle":"Spezie, condimenti e salse"},{"name":"limone","qty":1,"aisle":"Frutta e verdura"},{"name":"sale","unit":"q.b."},{"name":"olio extravergine","unit":"q.b."}]}'
post /api/recipes '{"title":"Curry di ceci e spinaci","source_type":"instagram","source_url":"https://www.instagram.com/reel/demo2","servings":2,"prep_minutes":30,"tags":["legumi","piccante"],"ingredients":[{"name":"ceci","qty":0.25,"unit":"kg","aisle":"Legumi e conserve"},{"name":"spinaci","qty":200,"unit":"g","aisle":"Frutta e verdura"},{"name":"latte di cocco","qty":400,"unit":"ml","aisle":"Legumi e conserve"},{"name":"cipolla","qty":1,"aisle":"Frutta e verdura"},{"name":"curry in polvere","qty":1,"unit":"cucchiaio"},{"name":"riso basmati","qty":160,"unit":"g","aisle":"Pasta, riso e cereali"}]}'
post /api/recipes '{"title":"Pasta alla Norma","source_type":"web","source_url":"https://ricette.giallozafferano.it/Pasta-alla-Norma.html","servings":4,"prep_minutes":45,"tags":["pasta","forno"],"ingredients":[{"name":"pasta","qty":320,"unit":"g","aisle":"Pasta, riso e cereali"},{"name":"melanzane","qty":2,"aisle":"Frutta e verdura"},{"name":"passata di pomodoro","qty":500,"unit":"ml","aisle":"Legumi e conserve"},{"name":"ricotta salata","qty":80,"unit":"g","aisle":"Latticini e uova"},{"name":"basilico","qty":1,"unit":"mazzetto","aisle":"Frutta e verdura"}]}'
post /api/recipes '{"title":"Frittata di zucchine","servings":2,"prep_minutes":20,"tags":["veloce","uova"],"ingredients":[{"name":"uova","qty":4,"aisle":"Latticini e uova"},{"name":"zucchine","qty":2,"aisle":"Frutta e verdura"},{"name":"parmigiano","qty":30,"unit":"g","aisle":"Latticini e uova"}]}'
post /api/recipes '{"title":"Tacos di lenticchie","source_type":"tiktok","source_url":"https://www.tiktok.com/@demo/video/5","status":"draft","servings":2,"ingredients":[{"name":"lenticchie","qty":200,"unit":"g"},{"name":"tortillas","qty":6},{"name":"avocado","qty":1}]}'

WEEK=$(curl -sf -b "$J" "$B/api/weeks/active" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
for id in 1 2 3; do post "/api/weeks/$WEEK/recipes" "{\"recipe_id\":$id}"; done
post /api/recurring '{"name":"latte","qty":2,"unit":"l","mode":"auto","aisle":"Latticini e uova"}'
post /api/recurring '{"name":"caffè","qty":1,"unit":"confezione","mode":"suggest","aisle":"Colazione e snack"}'
post "/api/weeks/$WEEK/shopping/items" '{"text":"cracker"}'
post "/api/weeks/$WEEK/shopping/items" '{"text":"6 yogurt"}'
echo "seeded $B (week $WEEK)"
