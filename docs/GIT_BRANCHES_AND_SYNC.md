# Git repos and branch sync

## Repositories

| Location      | Remote | Purpose |
|--------------|--------|---------|
| **algo/** (this project) | `origin` → [thinkswell/one-algo](https://github.com/thinkswell/one-algo) | Your full project (research, docs, openalgo, etc.) |
| **algo/openalgo/** | `origin` → [thinkswell/openalgo](https://github.com/thinkswell/openalgo) | Fork of OpenAlgo; your changes live on branch `update` |

## openalgo (fork)

- **`main`** – Matches the fork’s default branch; keep it in sync with upstream (or the fork’s `main`).
- **`update`** – Your working branch. Do your changes here and push to `origin update`.

### Keeping `update` in sync with `main`

From the **openalgo** directory:

```bash
cd openalgo

# 1. Fetch latest from the fork
git fetch origin

# 2. Update local main from origin
git checkout main
git pull origin main

# 3. Bring main into your update branch
git checkout update
git merge main

# 4. Push your updated branch
git push origin update
```

To sync with the **original** open source repo (if you add it as `upstream`):

```bash
git remote add upstream https://github.com/<original-org>/openalgo.git   # once
git fetch upstream
git checkout main
git merge upstream/main
git push origin main
git checkout update
git merge main
git push origin update
```

## one-algo (full project)

- Push the whole **algo** folder (including openalgo files) to **thinkswell/one-algo** as usual.
- `openalgo/.git` is ignored so one-algo stores openalgo as normal files, not a nested clone.

## Quick reference

```bash
# In algo/ – push full project
git push origin master   # or your branch

# In openalgo/ – push your openalgo changes
git checkout update
git add -A && git commit -m "Your message"
git push origin update
```
