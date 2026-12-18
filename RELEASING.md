# Releasing an update

For the repo owner. Only admins can create, move or delete `v*` tags here. If you forked this, your radar updates from your fork's tags.

The radar only runs tagged releases, and it reads its version number from the `VERSION` file, so the two have to match.

1. Change `VERSION` to the new number (e.g. `1.0.1`, no `v`), then commit and push it:

   ```sh
   git commit -m "Bump VERSION to 1.0.1" -- VERSION
   git push origin main
   ```

2. Tag it and check the version inside the tag:

   ```sh
   git tag v1.0.1
   git show v1.0.1:VERSION
   ```

3. If that printed `1.0.1`, push the tag:

   ```sh
   git push origin v1.0.1
   ```

   If it didn't, delete the tag w/ `git tag -d v1.0.1`, fix `VERSION`, and start over. W/ the wrong number, the radar keeps offering the same update and the automatic rollback doesn't work.

4. On the radar: MENU → CHECK UPDATE → INSTALL.

If a new version crashes 3 times in a row, the radar rolls back to the last one and won't offer that tag again, so ship the fix as a new tag.

The in-app update doesn't run `deploy/install.sh`. If `deploy/` changed, say in the release notes that it needs to be run again.

Keep `radar/guard.py` small and standard-library only, since it's what does the rollback.
