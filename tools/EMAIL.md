# The email list

Readers sign up on the site, get a confirmation email, and click the link (double opt-in). Only confirmed
addresses are ever mailed. You send each essay yourself by running one command. Nothing goes out on its own.

- The list lives in Cloudflare D1, a database in your own Cloudflare account (`josiahkoplick-letters`).
- Mail goes out through Resend. Replies to `letters@josiahkoplick.com` reach your inbox through Cloudflare Email Routing.
- Every signup stores the exact consent sentence the reader saw, the date and the page. That is your record under the Spam Act 2003.
- Every essay email names you as sender, says why the reader got it, and has an unsubscribe link that works at once.
  The Act allows five business days to honour it; this does it instantly.

## One-time launch steps

Do these in order, from the repo folder.

1. Make a Resend account (resend.com). Under Domains, add `josiahkoplick.com`. Resend gives you DNS records
   (SPF, DKIM, and a return-path record). Add them in Cloudflare under DNS for the domain, then press Verify in Resend.
   Create an API key (sending access only) and keep it somewhere safe.
2. Create the database and note the id it prints:
   ```bash
   npx wrangler@latest d1 create josiahkoplick-letters
   ```
3. Paste that id into `wrangler.jsonc` as `database_id`, replacing the all-zero placeholder.
4. Create the tables in the live database:
   ```bash
   npx wrangler@latest d1 migrations apply josiahkoplick-letters --remote
   ```
5. Give the Worker the Resend key, and a random salt for the abuse limit:
   ```bash
   npx wrangler@latest secret put RESEND_API_KEY
   npx wrangler@latest secret put IP_SALT      # paste any long random string
   ```
6. In Cloudflare, open Email, then Email Routing. Add a rule so `letters@josiahkoplick.com` forwards to your own inbox.
   (Resend sends as that address; this makes replies reach you.)
7. Deploy: `npx wrangler@latest deploy`. Then sign up with your own address on the live site and check the whole path.
8. Make sure `.assetsignore` lists `tools` and `migrations`, so those folders are not served as public files.

Optional, to bring Substack readers across: export subscribers from Substack (Settings, Exports), then

```bash
python3 tools/import_substack.py export.csv                  # dry run: counts only
python3 tools/import_substack.py export.csv --apply --remote # write them as confirmed
```

Only import people who agreed to hear from you on Substack. Tell them first that the list is moving.

## Sending an essay

Build the site first so `writing/index.json` has the essay. Then:

```bash
export RESEND_API_KEY=...                       # your Resend key, this terminal only
python3 tools/send.py my-essay-slug             # dry run: subject, count, preview file. Sends nothing.
python3 tools/send.py my-essay-slug --to you@example.com   # one test email to yourself
python3 tools/send.py my-essay-slug --send      # the real send; you type the slug to confirm
```

The tool refuses to send an essay twice, and stops at the first error from Resend. If it stops part-way, it keeps
the essay locked and writes a list of anyone not yet sent. Check the Resend dashboard before doing anything else.
If nothing at all went out and you want to try again, delete the row:

```bash
npx wrangler@latest d1 execute josiahkoplick-letters --remote --command "DELETE FROM sends WHERE slug = 'my-essay-slug'"
```

## Looking at the list

```bash
npx wrangler@latest d1 execute josiahkoplick-letters --remote --command "SELECT status, count(*) FROM subscribers GROUP BY status"
```

## Testing on your laptop

`bash tools/test_email_flow.sh` starts a local copy on port 8787 with a throwaway database and runs every path.
Nothing is sent: with no `RESEND_API_KEY` and a localhost `SITE_URL`, the confirmation email is printed in the log instead. On the real site a missing key sends nothing and logs an error (no addresses in the logs).

Abuse limits (worker.js): 20 signups per IP per hour (IPv6: per /64); at most 3 confirmation emails per inbox per 24 hours (Gmail dots and `+tags` count as one inbox); at most 60 confirmation emails per hour site-wide. The reply is the same, and takes the same time, whether or not the address is already on the list.
