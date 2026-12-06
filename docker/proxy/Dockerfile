# Egress proxy for the arm container: allows CONNECT to opencode.ai only.
#
#   docker build -t tessera-proxy:1 docker/proxy
FROM alpine:3.20
RUN apk add --no-cache tinyproxy
COPY tinyproxy.conf /etc/tinyproxy/tinyproxy.conf
COPY allow.filter /etc/tinyproxy/allow.filter
USER tinyproxy
CMD ["tinyproxy", "-d", "-c", "/etc/tinyproxy/tinyproxy.conf"]
