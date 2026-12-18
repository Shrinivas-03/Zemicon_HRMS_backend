# Zemicon Community deployment

The public Community runs on its own Discourse instance at `https://community.zemicon.in`. Visitors can read and search Forum and Showcase anonymously. Verified accounts can start questions and reply in Forum. Staff publish demonstrations, proofs of concept, and documentation in Showcase. Direct Showcase questions to Forum.

The container has its own PostgreSQL, Redis, uploads, and accounts. It connects to host Nginx through a Unix socket. Use separate Community credentials and keep the current Workspace DNS, cookie scope, and trusted origins. This deployment does not move Workspace posts or copy previously published resources. Copy approved public material into Showcase as staff.

## Provision the service

Run on the VPS with working Docker and host Nginx. Check disk and memory headroom first. Point the `community.zemicon.in` DNS A record to the VPS IPv4 address and add AAAA only if this host serves IPv6.

1. Install or reuse the official [Discourse Docker checkout](https://github.com/discourse/discourse_docker) at `/var/discourse`. Use a distinct launcher config named `zemicon-community`. The installation follows Discourse's [shared web server configuration](https://meta.discourse.org/t/run-other-websites-on-the-same-machine-as-discourse/17247).

   ```bash
   cd ~/Zemicon_HRMS_backend
   # Run the clone only if /var/discourse does not exist.
   sudo git clone https://github.com/discourse/discourse_docker.git /var/discourse
   sudo install -m 600 deploy/public-community/app.example.yml /var/discourse/containers/zemicon-community.yml
   sudoedit /var/discourse/containers/zemicon-community.yml
   ```

   Replace every `REPLACE_WITH_*` value before starting. Use the Zoho SMTP host for your mailbox region and plan, an authorized From address, and an app password where required. The example uses port 587 with STARTTLS and peer certificate validation. Keep the filled config on the VPS. The developer email is privileged at initial signup, so use a dedicated mailbox you control. [Discourse email configuration](https://meta.discourse.org/t/troubleshoot-email-on-a-new-discourse-install/16326)

   ```bash
   cd /var/discourse
   sudo ./launcher bootstrap zemicon-community &&
   sudo ./launcher start zemicon-community
   ```

2. Create the first admin through the [Discourse console](https://meta.discourse.org/t/create-an-admin-account-from-the-console/17274). Choose a dedicated password and confirm the grant only for the intended account. The setup wizard, if shown, can be completed after HTTPS is available.

   ```bash
   cd /var/discourse
   sudo ./launcher enter zemicon-community
   # Inside the container:
   rake admin:create
   exit

   ```

3. Issue an HTTPS certificate using the existing Certbot installation. If the hostname has no Nginx site yet, temporarily create a dedicated port 80 server with `server_name community.zemicon.in` and `location / { return 404; }`, enable it, and reload Nginx. Use your installed Certbot path, such as `/snap/bin/certbot` when installed via Snap.

   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot certonly --nginx -d community.zemicon.in
   ```

   Replace the temporary or previous public resources vhost for this hostname with `community.nginx.conf`. Keep one active Nginx site for this hostname. If Certbot displays a different certificate path, adjust both certificate directives first.

   ```bash
   cd ~/Zemicon_HRMS_backend
   sudo install -m 644 deploy/public-community/community.nginx.conf /etc/nginx/sites-available/zemicon-community
   # Run this once if the site symlink does not already exist.
   sudo ln -s /etc/nginx/sites-available/zemicon-community /etc/nginx/sites-enabled/zemicon-community
   sudo nginx -t && sudo systemctl reload nginx
   ```

   For a socket 502, check `sudo ./launcher logs zemicon-community` from `/var/discourse` and confirm the Nginx worker can reach the socket. Keep the database and configuration permissions restricted.

4. Open the public hostname and finish the setup wizard as the designated admin if it appears. Apply the category and registration defaults after the wizard.

   ```bash
   cd ~/Zemicon_HRMS_backend
   sudo docker exec -i --user discourse --workdir /var/www/discourse \
     -e RAILS_ENV=production zemicon-community bin/rails runner - \
     < deploy/public-community/provision.rb
   ```

   The template tracks the verified upstream `release/2026.11` maintenance branch. Review the supported release branch before each upgrade.

   The seed prints each category path and its permissions. It can be run again to restore its permissions and site defaults without duplicating categories. Discourse's default categories are preserved. If the fresh site includes an unused General category, restrict or remove it in the admin UI before sharing the site. Keep staff and moderation areas private.

## Launch verification

- As staff, publish an approved demonstration in Showcase. Confirm a logged-out browser can open it and the Forum. Anonymous readers should be prompted to sign in to participate.
- Register with a non-staff email address. Check receipt and completion of activation, then create a Forum question and reply as separate members. Check password reset mail too.
- Confirm a regular member can read Showcase and can neither create topics nor reply there. Confirm designated Zemicon staff can publish in Showcase and answer Forum questions.
- Check that Workspace-only routes and APIs do not serve HRMS data on the public host. Check that the Workspace session cookie remains host-only.
- Enable staff MFA, use named moderator accounts, and review the spam and flag queues. Keep the Discourse rate limits enabled.

Schedule Discourse backups including uploads, keep a protected copy outside the VPS, and verify restore before depending on the backups. To upgrade, follow [Discourse's self-hosted upgrade process](https://meta.discourse.org/t/how-do-i-upgrade-discourse/66964) and rehearse on a test instance.

The repository provides deployment artifacts. Actual DNS, TLS, SMTP delivery, and logged-in behavior must be verified on the deployed instance.
