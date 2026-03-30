# Reverse Proxy Examples

Mnemo listens on port **8000**. These are example configs — use whatever fits your setup.

---

## Nginx

```nginx
server {
    listen 80;
    server_name your-domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name your-domain.com;

    ssl_certificate     /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## Caddy

```
your-domain.com {
    reverse_proxy localhost:8000
}
```

Caddy handles TLS automatically.

---

## Traefik (with network_mode: host)

When using `network_mode: host` in docker-compose, Traefik labels are silently ignored.
Use a dynamic file config instead:

```yaml
# /etc/traefik/dynamic/mnemo.yml
http:
  routers:
    mnemo:
      rule: "Host(`your-domain.com`)"
      entrypoints: [websecure]
      tls:
        certResolver: letsencrypt
      service: mnemo
  services:
    mnemo:
      loadBalancer:
        servers:
          - url: "http://127.0.0.1:8000"
```

---

## No reverse proxy (direct)

For testing or private use, the app is accessible directly on port 8000:

```bash
# docker-compose.yml — expose the port instead of network_mode: host
services:
  mnemo2:
    ports:
      - "8000:8000"
```

Then set `BASE_URL=http://your-ip:8000` in `.env`.
