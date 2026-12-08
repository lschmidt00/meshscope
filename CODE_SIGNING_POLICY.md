# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org)

Signed are the Windows installers of MeshScope (NSIS `.exe` and `.msi`) and the binaries they
contain. They are built automatically by the GitHub Actions workflow
[`.github/workflows/desktop.yml`](.github/workflows/desktop.yml) from the source code in this
repository. No binary is signed that was not built by that workflow.

## Team roles

| Role | Members |
|---|---|
| Committers and reviewers | [lschmidt00](https://github.com/lschmidt00) |
| Approvers | [lschmidt00](https://github.com/lschmidt00) |

Every change from people outside the team (for example pull requests) is reviewed by a
committer before it is merged. Every signing request is approved manually by an approver.
All team members use multi-factor authentication for GitHub and SignPath.

## Privacy policy

This program will not transfer any information to other networked systems unless
specifically requested by the user or the person installing or operating it.

In detail:

- MeshScope only communicates with FRITZ! devices in the user's own local network. It reads
  data from them via TR-064 and never changes their settings.
- To find these devices, it sends SSDP discovery messages in the local network and, if
  needed, checks whether TCP port 49000 (TR-064) is open on addresses in the local subnet.
  The address range is limited to the user's own subnet.
- All measurements, reports and logs are stored locally on the user's computer. There is
  no cloud service, no telemetry and no update check.
- The router password is stored in the operating system's credential store
  (Windows Credential Manager).

Third-party components that may contact the internet:

- If the Microsoft Edge WebView2 Runtime is not installed, the installer downloads and
  installs it from Microsoft. Microsoft's privacy statement applies to that download.

## Uninstallation

MeshScope can be removed via *Settings → Apps* in Windows like any other application. Local
data remains in `%LOCALAPPDATA%\MeshScope` and can be deleted manually; the stored router
password can be removed in the Windows Credential Manager (entries containing `MeshScope`).
