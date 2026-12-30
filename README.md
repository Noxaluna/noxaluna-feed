# Noxaluna Bot

Bot de Noxaluna para la comunidad gamer en español. Publica en Discord avisos de Steam y reseñas del Mentor, con los embeds identificados como Juego Hispano.

## Estructura

- `steam/` Noxaluna Bot: ofertas, juegos gratis, eventos y estado de Steam, con su historial antiduplicados.
- `feed/` genera los feeds RSS de reseñas de los Mentores de Steam.
- `publicador/` lee los feeds y publica las reseñas nuevas en Discord, con historial, registro de envíos y rotación de imágenes.

## Estado

Repositorio en preparación. Los workflows están en modo manual mientras se completa la migración desde los repositorios anteriores; no publicar en automático hasta confirmar el cambio.

## Secretos necesarios

- `DISCORD_BOT_TOKEN`
- `FEEDS_JSON`
- `CURATOR_IDS`

Los valores se configuran en GitHub Actions secrets y nunca se guardan en el repositorio.
