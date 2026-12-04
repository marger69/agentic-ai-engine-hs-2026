# Cloud Storage Bucket - Erstellungsbericht

**Datum:** 2026-11-22  
**Projekt:** agentic-ai-engineering-515514

---

## ✅ Bucket Erstellung - ERFOLGREICH

### Bucket Details

| Eigenschaft | Wert |
|---|---|
| **Name** | `agentic-ai-eng-515514` |
| **GCS URL** | `gs://agentic-ai-eng-515514/` |
| **Standort** | europe-west3 (Region) |
| **Speicherklasse** | STANDARD |
| **Uniform Bucket-Level Access** | ✅ Aktiviert |
| **Soft Delete Policy** | 7 Tage (604.800 Sekunden) |
| **Public Access Prevention** | inherited |
| **Erstellt am** | 2026-11-22T14:50:33+0000 |
| **Projekt ID** | agentic-ai-engineering-515514 |

---

## 🔧 Durchgeführte Schritte

### 1. Billing-Konto überprüft
```powershell
gcloud billing accounts list
```
**Result:** 
- Account ID: `018DA3-361938-3361C7`
- Name: "Mein Rechnungskonto"
- Status: Open (aktiv)

### 2. Projekt mit Billing verbunden
```powershell
gcloud billing projects link agentic-ai-engineering-515514 \
  --billing-account=018DA3-361938-3361C7
```
**Result:**
```
billingAccountName: billingAccounts/018DA3-361938-3361C7
billingEnabled: true
projectId: agentic-ai-engineering-515514
```

### 3. Cloud Storage Bucket erstellt
```powershell
gcloud storage buckets create gs://agentic-ai-eng-515514 \
  --project=agentic-ai-engineering-515514 \
  --location=europe-west3 \
  --uniform-bucket-level-access
```
**Result:** ✅ Bucket erfolgreich erstellt

### 4. Bucket verifiziert
```powershell
gcloud storage buckets describe gs://agentic-ai-eng-515514
```
**Result:** Alle Eigenschaften korrekt konfiguriert

---

## 📋 Environment-Variablen Konfiguration

Die Datei [`.env.gcloud.template`] wurde mit dem Bucket-Namen aktualisiert:

```env
# Google Cloud Project Configuration
GOOGLE_CLOUD_PROJECT=agentic-ai-engineering-515514
GCLOUD_PROJECT=agentic-ai-engineering-515514

# Google Cloud Account
GOOGLE_CLOUD_ACCOUNT=markus.gerber.69@gmail.com

# Google Cloud Storage Bucket
GOOGLE_CLOUD_STORAGE_BUCKET=agentic-ai-eng-515514

# Application Default Credentials Path
GOOGLE_APPLICATION_CREDENTIALS=C:\Users\marku\AppData\Roaming\gcloud\application_default_credentials.json

# ADK Configuration
# ADK_PROJECT_ID=agentic-ai-engineering-515514
# ADK_BUCKET=agentic-ai-eng-515514

# Python Configuration
PYTHONPATH=.

# Optional: gcloud CLI configurations
GCLOUD_SDK_PYTHON=py -3.15
```

---

## 🚀 Verwendungsbeispiele

### Mit gcloud CLI

#### 1. Datei hochladen
```bash
gcloud storage cp <LOCAL_FILE> gs://agentic-ai-eng-515514/
```

#### 2. Verzeichnis hochladen
```bash
gcloud storage cp -r <LOCAL_DIR> gs://agentic-ai-eng-515514/
```

#### 3. Bucket-Inhalte auflisten
```bash
gcloud storage ls gs://agentic-ai-eng-515514/
gcloud storage ls -r gs://agentic-ai-eng-515514/  # Rekursiv
```

#### 4. Datei herunterladen
```bash
gcloud storage cp gs://agentic-ai-eng-515514/<FILE> <LOCAL_PATH>
```

#### 5. Datei löschen
```bash
gcloud storage rm gs://agentic-ai-eng-515514/<FILE>
```

#### 6. Bucket-Metadaten ansehen
```bash
gcloud storage buckets describe gs://agentic-ai-eng-515514
```

### Mit Python (google-cloud-storage)

#### Installation
```bash
py -3.15 -m pip install google-cloud-storage
```

#### Beispielcode

```python
from google.cloud import storage
import os

# Client initialisieren
client = storage.Client(project='agentic-ai-engineering-515514')
bucket = client.bucket('agentic-ai-eng-515514')

# Datei hochladen
blob = bucket.blob('my-file.txt')
blob.upload_from_filename('path/to/local/file.txt')

# Datei herunterladen
blob = bucket.blob('my-file.txt')
blob.download_to_filename('path/to/local/file.txt')

# Bucket-Objekte auflisten
for blob in bucket.list_blobs():
    print(blob.name)

# Datei löschen
blob = bucket.blob('my-file.txt')
blob.delete()
```

#### Mit Umgebungsvariablen
```python
import os
from google.cloud import storage

# ADC wird automatisch verwendet
bucket_name = os.getenv('GOOGLE_CLOUD_STORAGE_BUCKET')
project_id = os.getenv('GOOGLE_CLOUD_PROJECT')

client = storage.Client(project=project_id)
bucket = client.bucket(bucket_name)
```

---

## 🔒 Sicherheit & Best Practices

### ✅ Implementiert
- **Uniform Bucket-Level Access:** Aktiviert
  - Deaktiviert ACLs auf Objekt-Ebene
  - Vereinfacht Zugriffsmanagement
  - Bessere Sicherheit

- **Soft Delete Policy:** 7 Tage
  - Versehentlich gelöschte Dateien können wiederhergestellt werden
  - Automatische Bereinigung nach 7 Tagen

### 📋 Empfehlungen für Production

1. **Versioning aktivieren:**
   ```bash
   gcloud storage buckets update gs://agentic-ai-eng-515514 --versioning
   ```

2. **Lifecycle-Richtlinien setzen:** (z.B. alte Objekte archivieren)
   ```bash
   gcloud storage buckets update gs://agentic-ai-eng-515514 \
     --lifecycle-delete-age=30  # Nach 30 Tagen löschen
   ```

3. **Logging aktivieren:**
   ```bash
   gcloud storage buckets update gs://agentic-ai-eng-515514 \
     --log-bucket=<LOG_BUCKET> \
     --log-object-prefix=logs/
   ```

4. **Zugriff einschränken:**
   ```bash
   gcloud storage buckets add-iam-policy-binding gs://agentic-ai-eng-515514 \
     --member=serviceAccount:<SERVICE_ACCOUNT> \
     --role=roles/storage.objectViewer
   ```

---

## 📊 Kosten & Nutzung

### Kostenlos
- Erste 5 GB pro Monat (always free tier)
- API-Anfragen sind begrenzt kostenlos

### Bezahlung nach Verbrauch
- **Storage:** Ca. $0,020 pro GB/Monat (Standard, US)
- **Region:** europe-west3 kann etwas teurer sein als US-Regionen
- **Datenübertragung:** Egress aus GCP kostet Geld

### Monitoring
```bash
# Bucket-Größe prüfen
gcloud storage du gs://agentic-ai-eng-515514

# Cloud Console
# → https://console.cloud.google.com/storage/browser
```

---

## ✅ Checkliste für nächste Schritte

- [ ] `.env.gcloud.template` kopieren zu `.env` (falls noch nicht geschehen)
- [ ] `GOOGLE_APPLICATION_CREDENTIALS` Umgebungsvariable setzen
- [ ] `gcloud auth application-default login` abschließen (ADC erstellen)
- [ ] `google-cloud-storage` Python-Paket installieren
- [ ] Erstes Test-Upload durchführen
- [ ] Zugriffskontrolle konfigurieren (IAM-Rollen)
- [ ] Monitoring/Alerts in Cloud Console einrichten

---

## 📚 Weitere Ressourcen

- **GCS Dokumentation:** https://cloud.google.com/storage/docs
- **gsutil Cheat Sheet:** https://cloud.google.com/storage/docs/gsutil-cheat-sheet
- **Python Client Library:** https://github.com/googleapis/python-storage
- **GCS Best Practices:** https://cloud.google.com/storage/docs/best-practices

---

**Status:** ✅ Bucket einsatzbereit
**Nächster Schritt:** ADC-Authentifizierung abschließen und Python-Packages installieren
