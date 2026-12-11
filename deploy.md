# Despliegue en Google Cloud (Always Free + Cloud Run)

Guía paso a paso para desplegar **Car Tracking System** en Google Cloud (`us-east1`) dentro del tier **Always Free** y los **$10 USD/mes** de crédito:
- **PostGIS (`postgis/postgis:17-3.5`)**: en Docker dentro de una VM `e2-micro` Always Free (`us-east1-b`), **sin IPv4 pública** tras la instalación inicial (**Variante B** = $0/mes en IP y $0 en Cloud NAT).
- **FastAPI + Streamlit**: en **Cloud Run** (`min-instances=0`, `max-instances=2`), conectados a PostGIS por red privada mediante **Direct VPC egress** (`private-ranges-only`).
- **Seguridad**: Postgres nunca se expone a internet; SSH y túnel ETL van únicamente por **IAP** (`--tunnel-through-iap`); credenciales en **Secret Manager** con cuentas de servicio de mínimo privilegio.
- **Asistente IA**: Gemini (`gemini-2.5-flash`) con function calling sobre la API REST, protegido con rate limit por sesión y por minuto/día para mantener el gasto dentro del crédito.

> **Dónde correr estos comandos:** la forma más rápida en Windows es abrir **[Google Cloud Shell](https://shell.cloud.google.com/)** (ya trae `gcloud`, `docker`, `git` y `python3` listos en bash). Si prefieres usar tu PC, instala `gcloud` CLI y Docker primero y adapta las variables de bash a PowerShell.

---

## 0. Clonar tu fork y definir variables de sesión

En Cloud Shell, clona tu fork (no el repo `upstream`) y fija las variables base:

```bash
git clone https://github.com/jorge-burgos10/db-project-spring2026-cartracking-3neuronas.git
cd db-project-spring2026-cartracking-3neuronas

export PROJECT_ID="TU_PROJECT_ID"          # cámbialo por tu ID de proyecto GCP
export REGION="us-east1"
export ZONE="us-east1-b"
export AR_REPO="cartracking"
export VPC_NAME="cartracking-vpc"
export SUBNET_NAME="cartracking-subnet"
export VM_NAME="cartracking-postgis"

gcloud config set project "$PROJECT_ID"
```

---

## 1. Habilitar APIs y configurar alertas de presupuesto ($5 y $10)

```bash
gcloud services enable \
  compute.googleapis.com \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  iap.googleapis.com \
  billingbudgets.googleapis.com
```

Obtén tu `BILLING_ACCOUNT_ID` y crea el presupuesto de **$10 USD** con alertas al **50% ($5)** y **100% ($10)**:

```bash
export BILLING_ACCOUNT_ID=$(gcloud billing projects describe "$PROJECT_ID" --format="value(billingAccountName)" | cut -d'/' -f2)

gcloud billing budgets create \
  --billing-account="$BILLING_ACCOUNT_ID" \
  --display-name="cartracking-monthly-budget" \
  --budget-amount=10USD \
  --threshold-rule=percent=0.50 \
  --threshold-rule=percent=1.00
```

---

## 2. Red privada (VPC dedicada) y Firewall

Crear una VPC dedicada con una subred `/24` en `us-east1` es gratis y garantiza que solo Cloud Run (Direct VPC egress) e IAP puedan alcanzar la VM:

```bash
gcloud compute networks create "$VPC_NAME" --subnet-mode=custom

gcloud compute networks subnets create "$SUBNET_NAME" \
  --network="$VPC_NAME" \
  --region="$REGION" \
  --range=10.10.0.0/24
```

Reglas de firewall (solo para instancias con el tag `postgis-vm`):
1. SSH únicamente desde el rango oficial de **IAP** (`35.235.240.0/20`).
2. Puerto `5432` (Postgres) únicamente desde la subred de Cloud Run (`10.10.0.0/24`).

```bash
gcloud compute firewall-rules create allow-iap-ssh \
  --network="$VPC_NAME" \
  --direction=INGRESS \
  --action=ALLOW \
  --rules=tcp:22 \
  --source-ranges=35.235.240.0/20 \
  --target-tags=postgis-vm

gcloud compute firewall-rules create allow-cloudrun-postgres \
  --network="$VPC_NAME" \
  --direction=INGRESS \
  --action=ALLOW \
  --rules=tcp:5432 \
  --source-ranges=10.10.0.0/24 \
  --target-tags=postgis-vm
```

---

## 3. Cuentas de servicio (mínimo privilegio) y Secret Manager

Crea cuentas dedicadas para la VM, la API y Streamlit:

```bash
gcloud iam service-accounts create cartracking-vm-sa --display-name="CarTracking PostGIS VM"
gcloud iam service-accounts create cartracking-api-sa --display-name="CarTracking FastAPI"
gcloud iam service-accounts create cartracking-web-sa --display-name="CarTracking Streamlit"
```

Genera una contraseña fuerte para PostgreSQL y crea los secretos en **Secret Manager** con acceso de mínimo privilegio:
- `cartracking-api-sa` solo puede leer `db-password`.
- `cartracking-web-sa` solo puede leer `gemini-api-key`.

```bash
export DB_PASSWORD=$(openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 24)
echo "Guarda temporalmente DB_PASSWORD para el ETL y la VM: $DB_PASSWORD"

printf '%s' "$DB_PASSWORD" | gcloud secrets create db-password --data-file=-

gcloud secrets add-iam-policy-binding db-password \
  --member="serviceAccount:cartracking-api-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"

# Pega tu API key de Google AI Studio / Gemini cuando te la pida:
read -s -p "GEMINI_API_KEY: " GEMINI_KEY && echo
printf '%s' "$GEMINI_KEY" | gcloud secrets create gemini-api-key --data-file=-
unset GEMINI_KEY

gcloud secrets add-iam-policy-binding gemini-api-key \
  --member="serviceAccount:cartracking-web-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"
```

---

## 4. Crear la VM `e2-micro` Always Free e instalar PostGIS

La VM se crea con una IP efímera **temporal** para poder instalar Docker y descargar `postgis/postgis:17-3.5`. En el paso 6 la eliminaremos para dejarla en **$0/mes**.

```bash
gcloud compute instances create "$VM_NAME" \
  --zone="$ZONE" \
  --machine-type=e2-micro \
  --boot-disk-type=pd-standard \
  --boot-disk-size=20GB \
  --image-family=debian-12 \
  --image-project=debian-cloud \
  --network-interface="network=${VPC_NAME},subnet=${SUBNET_NAME}" \
  --tags=postgis-vm \
  --service-account="cartracking-vm-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --no-scopes
```

Anota la **IP privada interna** de la VM (la usará FastAPI en `DB_HOST`):

```bash
export VM_INTERNAL_IP=$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" --format="value(networkInterfaces[0].networkIP)")
echo "VM_INTERNAL_IP=$VM_INTERNAL_IP"
```

Entra por **IAP** a la VM e instala Docker + Docker Compose plugin:

```bash
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --tunnel-through-iap --command="
  sudo apt-get update &&
  sudo apt-get install -y ca-certificates curl &&
  sudo install -m 0755 -d /etc/apt/keyrings &&
  sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc &&
  sudo chmod a+r /etc/apt/keyrings/docker.asc &&
  echo \"deb [arch=\$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian \$(. /etc/os-release && echo \$VERSION_CODENAME) stable\" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null &&
  sudo apt-get update &&
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin &&
  sudo usermod -aG docker \$USER
"
```

Copia `deploy/vm/docker-compose.yml` a la VM, crea su `.env` y levanta PostGIS:

```bash
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --tunnel-through-iap --command="mkdir -p ~/postgis"
gcloud compute scp deploy/vm/docker-compose.yml "${VM_NAME}:~/postgis/docker-compose.yml" --zone="$ZONE" --tunnel-through-iap

gcloud compute ssh "$VM_NAME" --zone="$ZONE" --tunnel-through-iap --command="
  cat <<EOF > ~/postgis/.env
POSTGRES_USER=admin
POSTGRES_PASSWORD=${DB_PASSWORD}
POSTGRES_DB=car_tracking
EOF
  chmod 600 ~/postgis/.env &&
  cd ~/postgis &&
  sudo docker compose up -d &&
  sudo docker compose ps
"
```

---

## 5. Carga inicial de datos con el ETL (vía túnel IAP)

En una terminal (o en segundo plano) abre el túnel IAP hacia el puerto `5432` de la VM:

```bash
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --tunnel-through-iap -- -N -L 5432:127.0.0.1:5432 &
TUNNEL_PID=$!
```

Instala las dependencias del ETL en un entorno virtual y ejecuta `ETL/pipeline.py`:

```bash
python3 -m venv .venv-etl
source .venv-etl/bin/activate
pip install -r requirements.txt

cd ETL
DB_HOST=127.0.0.1 DB_PORT=5432 DB_NAME=car_tracking DB_USER=admin DB_PASSWORD="$DB_PASSWORD" \
  python3 pipeline.py --project-data ../project_data
cd ..

deactivate
kill "$TUNNEL_PID"
```

---

## 6. Quitar la IPv4 externa de la VM (Variante B = $0/mes)

Una vez que Docker y la imagen `postgis/postgis:17-3.5` están corriendo y los datos cargados, elimina el *access config* (`external-nat`) de la VM. Desde este momento la VM no tiene IP pública (cuesta **$0/mes**), sigue accesible por IAP para administración/ETL y por red privada desde Cloud Run:

```bash
gcloud compute instances delete-access-config "$VM_NAME" \
  --zone="$ZONE" \
  --access-config-name="external-nat"
```

*(Si en el futuro necesitas correr `apt update` o `docker pull` en la VM, puedes añadir temporalmente una IP efímera con `gcloud compute instances add-access-config "$VM_NAME" --zone="$ZONE"`, hacer el cambio y volver a ejecutar `delete-access-config`.)*

---

## 7. Artifact Registry y política de limpieza (≤ 0.5 GB gratis)

Crea el repositorio Docker en `us-east1` y aplica la política de limpieza [deploy/artifact-cleanup-policy.json](deploy/artifact-cleanup-policy.json) para conservar solo la última versión de cada imagen:

```bash
gcloud artifacts repositories create "$AR_REPO" \
  --repository-format=docker \
  --location="$REGION" \
  --description="Car Tracking containers"

gcloud artifacts repositories set-cleanup-policies "$AR_REPO" \
  --location="$REGION" \
  --policy=deploy/artifact-cleanup-policy.json \
  --no-dry-run

gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
```

Construye y sube las imágenes de la API y Streamlit:

```bash
export API_IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/api:latest"
export WEB_IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/web:latest"

docker build -f backend/Dockerfile.api -t "$API_IMAGE" .
docker push "$API_IMAGE"

docker build -f web_application/Dockerfile.web -t "$WEB_IMAGE" ./web_application
docker push "$WEB_IMAGE"
```

Verifica que el tamaño total en Artifact Registry no pase de 0.5 GB:

```bash
gcloud artifacts repositories describe "$AR_REPO" --location="$REGION" --format="value(sizeBytes)"
```

---

## 8. Desplegar FastAPI y Streamlit en Cloud Run

### 8.1 Backend (FastAPI) con Direct VPC egress hacia PostGIS

```bash
gcloud run deploy cartracking-api \
  --image="$API_IMAGE" \
  --region="$REGION" \
  --allow-unauthenticated \
  --service-account="cartracking-api-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --min-instances=0 \
  --max-instances=2 \
  --memory=512Mi \
  --cpu=1 \
  --network="$VPC_NAME" \
  --subnet="$SUBNET_NAME" \
  --vpc-egress=private-ranges-only \
  --set-env-vars="DB_HOST=${VM_INTERNAL_IP},DB_PORT=5432,DB_NAME=car_tracking,DB_USER=admin,DB_POOL_MAX=5" \
  --set-secrets="DB_PASSWORD=db-password:latest"

export API_URL=$(gcloud run services describe cartracking-api --region="$REGION" --format="value(status.url)")
echo "API URL: $API_URL"
curl -s "${API_URL}/health"
```

### 8.2 Frontend (Streamlit) con session affinity, WebSockets y Gemini con rate limit

```bash
gcloud run deploy cartracking-web \
  --image="$WEB_IMAGE" \
  --region="$REGION" \
  --allow-unauthenticated \
  --service-account="cartracking-web-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --min-instances=0 \
  --max-instances=2 \
  --memory=512Mi \
  --cpu=1 \
  --timeout=3600 \
  --session-affinity \
  --set-env-vars="API_BASE_URL=${API_URL}/api/v1,AI_ASSISTANT_ENABLED=true,GEMINI_MODEL=gemini-2.5-flash,AI_RATE_LIMIT_PER_MIN=10,AI_RATE_LIMIT_PER_DAY=200,AI_MAX_MESSAGES_PER_SESSION=15,AI_COOLDOWN_SECONDS=5" \
  --set-secrets="GEMINI_API_KEY=gemini-api-key:latest"

export WEB_URL=$(gcloud run services describe cartracking-web --region="$REGION" --format="value(status.url)")
echo "Demo pública lista en: $WEB_URL"
```

---

## 9. Verificación rápida post-despliegue

1. Abre `$API_URL/docs` para confirmar Swagger y prueba `GET /api/v1/vehicles`.
2. Abre `$WEB_URL` en el navegador, crea un usuario en **Signup**, inicia sesión y comprueba **Parking Areas**, **Road Segments**, **Vehicle Pings**, **Breadcrumb**, **Dashboard** y **AI Assistant** (p. ej. pregunta *"¿Cuántos vehículos hay?"* y *"¿Cuál es la capital de Francia?"* para comprobar el tool calling con Gemini y el bloqueo fuera de alcance).
3. Limpia tu variable local `unset DB_PASSWORD` si terminaste.
