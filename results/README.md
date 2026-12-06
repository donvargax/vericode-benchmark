# Arm P and Arm R runs on OpenCode

Model: `opencode-go/deepseek-v4.1-flash` through `opencode run`. One run at a time,
150 minute wall cap. Runs live outside the repo, in
`/home/yorch/.local/share/tessera/runs/<arm>-<rep>/`.

Files here: `prompt-arm-p.md`, `prompt-arm-r.md` (bundle/TASK.md plus the arm's
section of PLAN.md section 7), `score.py` (scorer driver).

## One-time setup

```bash
# arm image: needs a copy of the host opencode binary in the build context
ctx=$(mktemp -d) && cp /usr/bin/opencode "$ctx/opencode"
docker build -t tessera-arm:pbt -f docker/arm/Dockerfile "$ctx"
docker build -t tessera-proxy:1 docker/proxy
# egress: internal network plus a proxy that allows only opencode.ai
docker network create --internal tessera-arm
docker run -d --name tessera-proxy --network tessera-arm tessera-proxy:1
docker network connect bridge tessera-proxy
```

## One run

```bash
R=/home/yorch/.local/share/tessera/runs; A="--run-root $R --arm pbt --rep 1"   # arm: pbt or raw
python3 -m runner prepare $A --home-file results/prompt-arm-p.md:prompt.md \
    --home-file ~/.cache/opencode/models.json:.cache/opencode/models.json
python3 -m runner probe $A --phase pre
```

Login: copy only the OpenCode Console login (it serves opencode-go) into the run's own
fresh database, file to file, and delete the temp file. Never print or commit it.

```bash
H=$R/<arm>-<rep>/home; mkdir -p $H/.local/share/opencode
umask 077; T=$(mktemp)
opencode auth export --standalone opencode > "$T"
XDG_DATA_HOME=$H/.local/share HOME=$H opencode auth import --standalone "$T"
rm -f "$T"
```

Launch, collect, freeze:

```bash
python3 -m runner launch $A --image tessera-arm:pbt --network tessera-arm \
    --proxy http://tessera-proxy:8888 --opencode /home/arm/prompt.md --wall-cap 9000
python3 -m runner collect $A
python3 -m runner probe $A --phase post
python3 -m runner freeze $A
```

Events go to `sessions/events.jsonl`; `collect` reads them into `metrics.json`
(tokens: input, output, reasoning, cached read and write).

## Scoring

```bash
python3 -m runner score $A -- python3 -B results/score.py "$PWD"
```

`-B` matters: bytecode written into the frozen workspace makes `gate.json` report
`post_score_mutated: true`. The result is in `<run>/gate.json` and
`<run>/logs/scorer.stdout.log` (`passed`, `failed` tapes). Check that
`post_score_mutated` is false and `post_score_error` is null.
