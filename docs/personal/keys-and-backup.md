# Keys, recovery and backup

Everything SHIELD encrypts on your Mac (records numbers and notes, the
encrypted about-me, its unanswered-questions log, backups) uses **one master
key**. This page is how to keep that key safe, and how to get your data
onto a new or repaired machine, Mac, Windows or Linux.

## The master key

| Where it's remembered | When |
|---|---|
| macOS login Keychain, item "SHIELD records" | on a Mac (local to this Mac, not iCloud Keychain) |
| the system keyring (Windows Credential Manager, Linux Secret Service) | elsewhere, if the `keyring` package is installed (`uv pip install keyring`) |
| `~/.shield/master.key`, mode 600 | otherwise |

```bash
shield keys status      # where it is, and its fingerprint (e.g. 3F2A-9C01)
```

The fingerprint is a short id of the key (not the key). It's the same on
every device that has the key, and every backup records it.

## The recovery code: do this once

```bash
shield keys recovery
```

It shows the key as 14 groups of 4 letters and digits. **Write it on paper or
save it in a password manager.** Not in a note, an email, a chat or a photo.

With the code, a new machine opens everything again. Without the code and
without any device that still remembers the key, nobody can open the
encrypted data, including you. That's the price of encryption that no
company can unlock.

```bash
shield keys restore     # on a new or repaired machine: type the code
```

It won't replace a different key already on that device unless you add
`--replace` (anything that key encrypted would stop opening).

To check that the code you saved (in Passwords, or on paper) is the right
one, without changing anything:

```bash
shield keys check       # type the code; says "Matches" or "Doesn't match"
```

## Backup

```bash
shield backup /Volumes/MyDrive/SHIELD
```

One file, `shield-backup-YYYYMMDD-HHMMSS.shieldbak`, with everything in
`~/.shield` (about-me, records, lists, memory, actions, settings, push
keys...) and the records folder if it lives elsewhere. Databases are copied
safely while the server runs. Caches, logs, downloaded models and the key
itself are left out.

- **Encrypted** with the master key (AES-256-GCM, a fresh key per backup
  derived from it). A cut-off, damaged or edited file is refused.
- **Portable:** a plain, documented format (a tar archive inside), so it
  restores on macOS, Windows or Linux.
- **Where to put it:** an external drive; ideally two, one kept somewhere
  else. Because it's encrypted, a copy in iCloud Drive or another cloud
  folder is only scrambled data to that company; whether you do that is
  your choice, it's never automatic.

### Test a backup

```bash
shield backup --verify ~/SHIELD-backups     # the newest .shieldbak there
shield backup --verify /Volumes/MyDrive/SHIELD/shield-backup-20270110-090000.shieldbak
```

It decrypts the whole backup in memory with this device's key, checks every
file against the backup's list of files, runs SQLite's integrity check on
each database, and opens the encrypted about-me and records numbers. It
writes nothing. "OK: this backup restores with this key" means a restore
would work.

To test the whole path to a new machine, `keys check` plus `backup
--verify` is enough: the code gives the same key, and that key opens the
backup.

Time Machine still matters: it backs up the Keychain along with the files,
so restoring a whole Mac from it needs no recovery code.

## Restore (new Mac, repaired Mac, or another OS)

1. Install SHIELD (see the new-Mac guide).
2. Stop the server if it's running:
   `launchctl bootout gui/$(id -u)/com.shield.server`
3. Restore:

   ```bash
   shield restore /Volumes/MyDrive/SHIELD/shield-backup-20270110-090000.shieldbak
   ```

   If the device has no key yet, it asks for your recovery code first. The
   current `~/.shield` is moved to `~/.shield.before-restore-<time>`, never
   deleted.
4. Start SHIELD again.

On Windows or Linux, records, about-me, lists and memory come back; reading
Apple Mail and Calendar needs macOS.

## Encrypted about-me

```bash
shield about encrypt    # once
shield about edit       # from then on
```

`encrypt` replaces `about-me.toml` with `about-me.toml.enc`, overwrites and
deletes the plain file, encrypts the backups Sam made of it, and deletes the
on-disk about-me database (it holds the same details). From then on:

- `shield about edit` opens a private copy in your editor (`$EDITOR`, or
  TextEdit on a Mac: save, then close the window), checks it, encrypts it
  again and wipes the copy. A version with mistakes isn't saved; it offers
  to reopen it.
- The about-me database lives in memory only and is rebuilt from the
  encrypted file when SHIELD starts (a fraction of a second).
- Sam's approved changes, their backups and the log of questions Sam
  couldn't answer are written encrypted.
- `shield about decrypt ~/Desktop/about-me.toml` writes a plain copy if you
  need one; delete it afterwards.

What it protects against: copies of the file going somewhere they
shouldn't (a backup, a sync folder, an accidental `git add`, an AI tool
reading files in your home folder). FileVault protects the disk as a
whole; turn it on in System Settings › Privacy & Security.
