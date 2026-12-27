# Changelog

## 0.6.0
- **Gli avvisi non si perdono più**: ogni avviso ha un numero e resta su disco (`/config/alba/coda`) finché il Centro eventi conferma. Riprova dopo pochi secondi, poi ogni minuto, anche dopo il riavvio di Home Assistant. Prima le emergenze. Lo stesso avviso non arriva mai due volte.
- Se ci sono avvisi non consegnati Home Assistant lo scrive (notifica e «Avvisi non ancora consegnati ad Alba»).
- Funziona anche con un Centro eventi più vecchio della 0.12.
- **«Ho visto» non ferma più Alba**: dice solo chi ha visto e quando. Il reperibile viene avvisato lo stesso.

## 0.5.1
- Allarmi critici (fumo, CO, pulsante d'aiuto): prima la notifica critica, poi una notifica normale con «Ho visto» (su iPhone i pulsanti nelle notifiche critiche restavano su «Loading Actions…»).

## 0.5.0
- Opzione **Centro eventi Alba**: l'app installa e aggiorna da sola il pacchetto `packages/alba_eventi.yaml` e i blueprint Alba (niente più copia a mano né importazione da GitHub).
- Telefoni della famiglia scelti con l'etichetta «Famiglia» sui dispositivi (niente nomi da scrivere nel YAML).
- Dopo un aggiornamento del pacchetto l'app controlla la configurazione e riavvia Home Assistant.

## 0.4.0
- Pubblicata nel repository GitHub di Alba: installazione e aggiornamenti dallo Store di Home Assistant.
- Concentratore indicato con un nome DNS: se il collegamento si interrompe, l'app risolve di nuovo il nome ogni 2 minuti.
- Nomi e descrizioni dei campi di configurazione in italiano.

## 0.3.0
- Porta standard di Home Assistant: 80.

## 0.2.1
- Campi della configurazione facoltativi (l'app si installa anche prima di essere configurata).
