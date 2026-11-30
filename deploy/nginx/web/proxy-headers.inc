proxy_set_header Host $host;
# $remote_addr is the real visitor here (set_real_ip_from / real_ip_header in default.conf). Never append client-sent values.
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto $eko_proto;
