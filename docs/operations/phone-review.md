# Check ApplyPilot and take over from your phone

## What runs unattended

The scheduled review script discovers permitted listings, scores jobs and prepares
CVs. Add `--write-review-queue` to the scheduled job after checking a preview.
That sends prepared applications to the review queue on each cycle. The dashboard
shows the last stage reported, plus the time it was recorded. If the Mac loses
power or the process is terminated abruptly, that entry can remain the last
reported stage until the next cycle.

Final submissions require a person in this build. LinkedIn restricts unauthorized
automation, and Indeed prohibits automation of Indeed Apply outside its official vendors and tooling.
An employer's external application can have a different policy. A public postings
API is distinct from a submission API. For example, Greenhouse allows public reads
but requires an employer's Job Board API key to submit through its API.
Authorized submission adapters would require site-specific permission,
confirmation receipts and duplicate protection. CAPTCHA and MFA are handoff
points.

[LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement) ·
[Indeed terms](https://www.indeed.com/legal) ·
[Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html)

## Control the Mac from the phone

Use Chrome Remote Desktop for the shortest setup if you already use Chrome.
On the Mac, open [Remote Access](https://remotedesktop.google.com/access).
Enable remote access, choose a PIN and grant the macOS Screen Recording and
Accessibility permissions when prompted. Open Chrome Remote Desktop on the
phone with the same Google account, choose the Mac and enter the PIN.
Keep the Mac awake and connected. Test a connection while you're at the Mac
before relying on it away from home.

Use the remote desktop to open ApplyPilot's dashboard on the Mac. If an
application is already open, take over that existing browser window so its
form and session stay intact. Solve any challenge there and verify the
confirmation when you submit. AnyDesk is also suitable if you already have
remote access configured. Tailscale provides a private network and can carry a
screen-sharing connection when paired with a remote desktop client.

[Chrome Remote Desktop setup](https://support.google.com/chrome/answer/1649523)

## Optional phone dashboard through Tailscale

Install Tailscale on both devices and sign in to the same tailnet. On the
Mac, run `tailscale status` to find its exact MagicDNS name, for example
`my-mac.example.ts.net`. From the ApplyPilot checkout run:

```bash
.venv/bin/applypilot dashboard --serve --allowed-host my-mac.example.ts.net
```

Leave that command running. In another Terminal window on the Mac, run:

```bash
tailscale serve --bg http://127.0.0.1:8765
```

Open the HTTPS address printed by Serve from your phone while connected to the
tailnet. Keep its access limited to your own devices or accounts. Use **Serve**
for private access. The live page reads the database on refresh and excludes
inline CVs, agent logs and email tracking notes. It includes job titles,
tracking states, handoff instructions and external application links. A job
opened from your phone uses the phone's browser session. Use remote desktop
when you need the Mac's existing session. The live view has no submission or
remote-control endpoints.

[Private Tailscale Serve setup](https://tailscale.com/docs/features/tailscale-serve)

## Prefill a permitted employer application

Run `.venv/bin/applypilot doctor` first to check your profile, plain-text
CV, LM Studio model and Chrome installation.

For an employer board where you have permission to automate form filling,
add the appropriate variable to `~/.applypilot/.env`. The slug is the
employer segment in the hosted application URL. Separate multiple slugs
for the same provider with commas.

```dotenv
APPLYPILOT_PREFILL_GREENHOUSE_BOARDS=permitted-greenhouse-board
APPLYPILOT_PREFILL_LEVER_BOARDS=permitted-lever-board
APPLYPILOT_PREFILL_ASHBY_BOARDS=permitted-ashby-board
```

With Chrome installed, open the highest-scored eligible review:

```bash
.venv/bin/applypilot apply --prefill-next
```

Use `--prefill 'QUEUED_JOB_URL'` to select a specific job. The temporary
Chrome profile fills recognized empty name, email and phone fields and
selects the tailored CV when it finds the supported file input. Check the
name and confirm the attachment. Review existing answers and complete
screening questions, consent fields and identity challenges yourself.
An unsupported form stays available for manual completion.

You can finish from your phone using Chrome Remote Desktop. After pressing
Submit in the employer's form and seeing confirmation, enter a receipt
ID or short note in the Terminal to record the application and close the
window. Leave the note blank to keep the job in review.
