ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:latest
FROM ${BUILD_FROM}
RUN apk add --no-cache wireguard-tools nftables iproute2 curl
COPY run.sh /run.sh
COPY eventi /alba/eventi
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
