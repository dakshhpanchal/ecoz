# Lock your secrets when you leave

You may keep the screen lock relaxed at home, but still not want your password manager open while
you're out of the room. When your phone walks away from the laptop, Penger can lock:

| Item | What happens | Setting |
|---|---|---|
| **KeePassXC databases** | KeePassXC locks every open database (`lockAllDatabases` over D-Bus) | `keepassxc` |
| **SSH agent keys** | The agent forgets its keys (`ssh-add -D`) | `ssh` |
| **GPG passphrases** | gpg-agent forgets the passphrases it cached (`gpgconf --reload gpg-agent`) | `gpg` |
| **GNOME Keyring or KWallet** | The Secret Service locks its collections; KWallet closes its wallets | `keyring` |

You unlock them again as usual when you need them: KeePassXC asks for its password, `ssh` asks for
the key's passphrase, and so on.

Each one is a separate switch, and all are **off by default**, so nothing locks halfway through
something you're doing without you asking for it. This is a fixed list: Penger only ever makes these
exact calls, never a command from a setting. For anything else, use a `phone-leave`
[hook](hooks.md).

## Switching it on

In the app's Settings, under **Lock my secrets when I leave**, or:

```sh
penger proximity on          # needed: this follows the phone's Bluetooth beacon
penger secrets keepassxc on
penger secrets ssh on
penger secrets                # shows what's on
penger secrets lock           # lock the switched-on ones now, to try it
```

## When it happens

It uses the same judgement as auto-lock: the phone has to have been near first, and then clearly
away for about half a minute; a phone lying still beside the laptop doesn't count. Like auto-lock,
it waits while you're using the laptop, so if somebody else carries your phone off while you work,
nothing locks. It works whether or not auto-lock is on, so your secrets can lock even when the screen
doesn't.

It only follows Bluetooth. Losing the Wi-Fi connection to the phone never locks anything.

## If SSH keys don't get removed

`ssh-add` has to find your agent, which it does through `SSH_AUTH_SOCK`. The Penger service gets its
environment from your systemd user session. If `penger secrets lock` in a terminal works but the
automatic one says "no SSH agent" in `journalctl --user -u penger`, make the variable known to the
user session, for example in `~/.config/environment.d/ssh.conf`:

```
SSH_AUTH_SOCK=${XDG_RUNTIME_DIR}/ssh-agent.socket
```

(use the socket your agent actually uses), then log out and in again.
