# Noxaluna Feed

Feed Mentor genera los RSS. Publicador procesa todos los feeds configurados para Discord. Los avisos de Steam están en el repositorio independiente noxaluna-bot.

Ejecuta cada script desde su propia carpeta. El generador requiere CURATOR_IDS. Publicador usa FEEDS_JSON y, en producción, DISCORD_BOT_TOKEN. Mantén la configuración en GitHub Actions. El modo por defecto es DRY_RUN.

Instala el entorno con `python -m pip install -r requirements.txt`. Las versiones fijadas incluyen las dependencias transitivas. Para validar o recuperar una ejecución consulta [VALIDACION-G.md](VALIDACION-G.md).
