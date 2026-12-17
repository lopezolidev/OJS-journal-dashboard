# Dashboard de Auditoría de Metadatos OJS

Panel web en Python + HTML/Chart.js que consulta dinámicamente la API REST de OJS 3.5 para detectar metadatos faltantes por artículo y por autor:

- **Artículo:** Palabras clave (`keywords`)
- **Por autor:** Nombre (`givenName`), Apellido (`familyName`), Institución (`affiliations` / `affiliation`), `ORCID` y Correo electrónico (`email`)

## Configuración rápida

1. Crea `.env` a partir de `.env.example` y coloca tu token nuevo de OJS:
   ```bash
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```
   *(Recuerda generar un nuevo token en tu perfil de OJS si el anterior se compartió en pruebas).*

2. Arranca el servidor del dashboard:
   ```bash
   python3 server.py
   ```

3. Abre en tu navegador:
   `http://127.0.0.1:8050`

## Ejecutar pruebas unitarias

```bash
python3 -m unittest discover -s tests -v
```
