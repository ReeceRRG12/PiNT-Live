# Encrypted workspaces

**Available from PiNT Live v2.2.0.** Earlier versions cannot open encrypted workspaces. Open a copy in the version that saved it or a newer one. v2.2.0 can refuse copies saved by v2.2.1.

## Save a copy

1. Choose **Workspace → Save encrypted copy**. A historical poll is selected by default when results exist. To include the current switch list, check every host and vendor first. The list starts selected if the open workspace already holds one. The poll and list can belong to different sites. You can save either section or both.
2. Enter and confirm a unique passphrase of at least 16 characters and at most 1,024 UTF-8 bytes. Case, spaces and Unicode spelling matter. Use a password manager and keep the passphrase separate from the file. **There is no reset or recovery key.**
3. Pick a new, neutral filename ending in `.pintlive` in a private local folder. PiNT Live checks the encrypted bytes and authenticates them before creating the final name. Keep a separate backup and test that you can open it.

A new passphrase protects only the new copy. An earlier file, backup or plain JSON original remains readable in its original form. To convert a saved poll, use **Open** for the JSON file, then save an encrypted copy. If the original has duplicate keys, raw output, unknown fields or unsupported data, conversion is refused. Keep the original. Ordinary JSON opening and comparison still use the existing compatibility rules.

## Open and lock

Use **Workspace → Open encrypted workspace** and enter the passphrase. Review any targets before continuing. A successful open starts a fresh session. It brings back no logins, imported addresses, comparison baseline, retry state, watches or SSH approvals. Each listed target receives a new row identity. Repeated hosts remain separate. Check the site before entering new logins and choosing **Poll**. Opening makes no connections to the switches.

While **Workspace open** is shown, **Save** creates another encrypted copy. **Lock workspace** clears the session and returns to an empty switch list. Reopen the file to unlock it. Save, discard or cancel if prompted about unsaved changes. A partial save leaves omitted changes pending. Finish any running poll, watch or export before changing workspaces.

| Command | macOS | Windows |
| --- | --- | --- |
| Save encrypted copy | ⌘ ⇧ S | Ctrl+Shift+S |
| Open encrypted workspace | ⌘ ⇧ O | Ctrl+Shift+O |
| Lock workspace | ⌘ ⇧ L | Ctrl+Shift+L |

## What remains visible

- A historical poll includes potentially sensitive hostnames, addresses, VLANs, MACs, descriptions, timings and diagnostics. Descriptions and other free text can contain secrets. Only hosts and vendors belong to the optional target list. Password fields, raw CLI output, ARP/DHCP imports and comparison files are excluded.
- **Export unencrypted poll JSON**, Excel exports and clipboard copies expose plaintext. An Excel export can include imported address matches and temporary working files. Raw output from a new poll needs a separate confirmation. Check the destination and who can read it. Opening ordinary JSON leaves the protected session and restores ordinary JSON saving.
- The filename, size and filesystem dates remain visible. An unlocked computer, screenshots, process memory, swap, crash dumps, clipboard history, operating system recent items and synced versions are outside the file protection. Lock is manual. It cannot guarantee memory erasure or remove copies elsewhere.

## Storage and recovery

The v1 envelope uses the `cryptography` library with Argon2id (64 MiB, three passes, four lanes) and AES-256-GCM. Each copy has a new 16-byte salt and 12-byte nonce. The header is authenticated. Authentication failure gives the same message for a wrong passphrase and damaged ciphertext. Check the exact passphrase or try a known-good backup. Opening an authentic copy cannot identify the author or tell you whether it is the latest version.

The encrypted payload is limited to 16 MiB, with at most 4,096 targets. Choose a trusted local folder that supports hard links, with local NTFS required on Windows. Existing names, links and unsupported destinations are refused. Do not use a shared folder that others can modify. The app stages ciphertext only. There is no autosave or automatic recovery. If the outcome is uncertain after a storage error, keep the last good copy and verify the new file before relying on it. An interrupted save can leave a temporary encrypted file or two names for the same file. The saved copy still opens, and you can then delete the leftover `.pint-….tmp` file. A second hard link is not an independent backup.

[Synthetic package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52856539510) checked all six platform directions and the permissions of newly created files. Physical devices, real customer files and power loss remain unverified.
