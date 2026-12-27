#!/usr/bin/with-contenv bashio
# Alba Connect 0.6 – app: tunnel WireGuard in uscita verso il concentratore Alba
set -euo pipefail

IF=alba0
ADDRESS=$(bashio::config 'address')
PRIVKEY=$(bashio::config 'private_key')
SRVKEY=$(bashio::config 'server_public_key')
ENDPOINT=$(bashio::config 'endpoint')
TECHNET=$(bashio::config 'tech_network')
PORTS=$(bashio::config 'allowed_tcp_ports')
SERVER_IP="10.88.0.1"
[[ "${ADDRESS}" =~ ^10\.88\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || bashio::exit.nok "Indirizzo non valido: ${ADDRESS}"

for v in ADDRESS PRIVKEY SRVKEY ENDPOINT TECHNET PORTS; do
    [[ -n "${!v}" && "${!v}" != "null" ]] || bashio::exit.nok "Configurazione incompleta: manca ${v}. Incollare il blocco fornito da alba-connect client-add."
done

cleanup() {
    bashio::log.info "Arresto del tunnel ${IF}"
    nft delete table inet alba_connect 2>/dev/null || true
    ip link del "${IF}" 2>/dev/null || true
    exit 0
}
trap cleanup TERM INT

# Interfaccia WireGuard (modulo del kernel di Home Assistant OS)
ip link del "${IF}" 2>/dev/null || true
ip link add "${IF}" type wireguard || bashio::exit.nok "Impossibile creare l'interfaccia WireGuard (kernel senza modulo wireguard?)"
umask 077
printf '%s\n' "${PRIVKEY}" >/tmp/alba.key
wg set "${IF}" private-key /tmp/alba.key \
    peer "${SRVKEY}" endpoint "${ENDPOINT}" persistent-keepalive 25 \
    allowed-ips "${TECHNET},${SERVER_IP}/32"
rm -f /tmp/alba.key
ip address add "${ADDRESS}/32" dev "${IF}"
ip link set "${IF}" up
ip route replace "${TECHNET}" dev "${IF}"
ip route replace "${SERVER_IP}/32" dev "${IF}"
bashio::log.info "Tunnel ${IF} attivo: ${ADDRESS} -> ${ENDPOINT}"

# Firewall locale: dal tunnel solo le porte consentite (default 80) e il ping; mai verso la LAN o i container
nft -f - <<EOF
table inet alba_connect
delete table inet alba_connect
table inet alba_connect {
    chain input {
        type filter hook input priority filter - 5; policy accept;
        iifname "${IF}" ct state established,related accept
        iifname "${IF}" ip saddr ${TECHNET} tcp dport { ${PORTS} } accept
        iifname "${IF}" ip saddr ${TECHNET} icmp type echo-request accept
        iifname "${IF}" counter drop
    }
    chain forward {
        type filter hook forward priority filter - 5; policy accept;
        iifname "${IF}" counter drop
        oifname "${IF}" ct state established,related accept
        oifname "${IF}" counter drop
    }
}
EOF
bashio::log.info "Firewall del tunnel attivo: consentite porte ${PORTS} dalla rete tecnici ${TECHNET}"

# Centro eventi Alba: pacchetto e blueprint installati e aggiornati dall'app (opzione "eventi").
install_eventi() {
    local cfg=/homeassistant changed=0 src dst
    [[ -d "${cfg}" ]] || { bashio::log.warning "Cartella di configurazione di Home Assistant non disponibile"; return; }
    mkdir -p "${cfg}/packages" "${cfg}/blueprints/automation/alba" "${cfg}/alba"
    # Prima il programma della coda, poi il pacchetto che lo usa. Non serve riavviare Home Assistant se cambia solo lui.
    # La cartella alba/coda (avvisi in attesa) non si tocca mai.
    if ! cmp -s /alba/eventi/alba_coda.py "${cfg}/alba/alba_coda.py"; then
        cp /alba/eventi/alba_coda.py "${cfg}/alba/alba_coda.py.nuovo" && mv "${cfg}/alba/alba_coda.py.nuovo" "${cfg}/alba/alba_coda.py" \
            && bashio::log.info "Centro eventi: aggiornato alba/alba_coda.py"
    fi
    for src in /alba/eventi/alba_eventi.yaml /alba/eventi/blueprints/*.yaml; do
        if [[ "${src}" == */blueprints/* ]]; then dst="${cfg}/blueprints/automation/alba/$(basename "${src}")"
        else dst="${cfg}/packages/alba_eventi.yaml"; fi
        if ! cmp -s "${src}" "${dst}"; then
            cp "${src}" "${dst}" && changed=1 && bashio::log.info "Centro eventi: aggiornato ${dst#${cfg}/}"
        fi
        # Copie dello stesso blueprint importate a mano (es. da GitHub): aggiornate anche quelle
        if [[ "${src}" == */blueprints/* ]]; then
            local other
            for other in "${cfg}"/blueprints/automation/*/"$(basename "${src}")"; do
                [[ -f "${other}" && "${other}" != "${dst}" ]] || continue
                if ! cmp -s "${src}" "${other}"; then
                    cp "${src}" "${other}" && changed=1 && bashio::log.info "Centro eventi: aggiornato ${other#${cfg}/}"
                fi
            done
        fi
    done
    # I pacchetti devono essere attivi in configuration.yaml (si aggiunge solo se non c'è già "homeassistant:")
    if ! grep -qE '^\s+packages:' "${cfg}/configuration.yaml"; then
        if grep -qE '^homeassistant:' "${cfg}/configuration.yaml"; then
            bashio::log.warning "Centro eventi: aggiungere a mano 'packages: !include_dir_named packages' sotto 'homeassistant:' in configuration.yaml"
        else
            printf '\nhomeassistant:\n  packages: !include_dir_named packages\n' >>"${cfg}/configuration.yaml"
            changed=1
            bashio::log.info "Centro eventi: pacchetti attivati in configuration.yaml"
        fi
    fi
    if [[ "${changed}" == 1 ]]; then
        # Riavvio solo se la configurazione è valida
        local res
        res=$(curl -sf -X POST -H "Authorization: Bearer ${SUPERVISOR_TOKEN}" http://supervisor/core/api/config/core/check_config || true)
        if [[ "${res}" == *'"result":"valid"'* || "${res}" == *'"result": "valid"'* ]]; then
            bashio::log.info "Centro eventi: configurazione valida, riavvio di Home Assistant"
            curl -sf -X POST -H "Authorization: Bearer ${SUPERVISOR_TOKEN}" http://supervisor/core/api/services/homeassistant/restart >/dev/null || true
        else
            bashio::log.error "Centro eventi: configurazione NON valida, Home Assistant non riavviato. Controllare Impostazioni → Riparazioni. Risposta: ${res}"
        fi
    else
        bashio::log.info "Centro eventi: pacchetto e blueprint già aggiornati"
    fi
}
if bashio::config.true 'eventi'; then
    install_eventi
fi

# Controllo periodico del collegamento.
# Se il concentratore è indicato con un nome DNS e il contatto manca da più di 3 minuti,
# ogni 2 minuti si risolve di nuovo il nome (il concentratore può aver cambiato indirizzo).
HOST="${ENDPOINT%:*}"
IS_NAME=0
[[ "${HOST}" =~ ^[0-9.]+$ || "${HOST}" == \[* ]] || IS_NAME=1
last=""
last_resolve=$(date +%s)
while true; do
    hs=$(wg show "${IF}" latest-handshakes | awk '{print $2}')
    now=$(date +%s)
    if [[ -n "${hs}" && "${hs}" != 0 && $((now - hs)) -lt 180 ]]; then
        state="Collegato al server Alba"
    else
        state="In attesa del server Alba (nessun contatto negli ultimi 3 minuti)"
        if [[ "${IS_NAME}" == 1 && $((now - last_resolve)) -ge 120 ]]; then
            last_resolve=${now}
            if wg set "${IF}" peer "${SRVKEY}" endpoint "${ENDPOINT}" 2>/dev/null; then
                bashio::log.info "Indirizzo del concentratore risolto di nuovo: $(wg show "${IF}" endpoints | awk '{print $2}')"
            else
                bashio::log.warning "Impossibile risolvere ${HOST}: controllare la connessione a internet e il DNS"
            fi
        fi
    fi
    if [[ "${state}" != "${last}" ]]; then
        bashio::log.info "${state}"
        last="${state}"
    fi
    sleep 30 &
    wait $!
done
