# AutoClips

Publica automáticamente en TikTok los videos nuevos de una carpeta de Google Drive, cada 15 minutos, con GitHub Actions.

## Secrets necesarios (Settings → Secrets and variables → Actions)
- `TIKTOK_CLIENT_KEY`
- `TIKTOK_CLIENT_SECRET`
- `TOKEN_KEY` (una contraseña larga inventada; cifra los tokens)
- `GDRIVE_SA_JSON` (JSON de la cuenta de servicio de Google Cloud)
- `DRIVE_FOLDER_ID` (ID de la carpeta de Drive)

## Primera vez
1. Autoriza la app en TikTok y copia el code de la página /callback/.
2. Actions → "Conectar TikTok (una vez)" → Run workflow → pega el code.
