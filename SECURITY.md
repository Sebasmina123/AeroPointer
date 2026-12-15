# Política de seguridad

## Compromiso de privacidad

AeroPointer procesa la imagen de la cámara **íntegramente en tu equipo**:

- Los fotogramas existen solo en memoria y nunca se escriben en disco ni se envían por red.
- No hay cuentas, analítica ni telemetría.
- La única conexión de red es la descarga del modelo público `hand_landmarker.task` desde Google Cloud Storage, que se verifica con su huella SHA-256 antes de usarse.
- El control real del mouse se inyecta con `SendInput` y solo se activa tras una confirmación explícita; nunca se guarda como modo de arranque.

## Informar de una vulnerabilidad

Si encuentras un problema de seguridad (por ejemplo, una forma de que la app mueva el mouse o pulse botones sin consentimiento, de que se filtre contenido de la cámara o de que se ejecute código no deseado):

1. **No abras un issue público** con los detalles.
2. Usa [GitHub Security Advisories](https://github.com/Sebasmina123/AeroPointer/security/advisories/new) para enviar un informe privado.
3. Incluye la versión afectada, los pasos para reproducirlo y el impacto que crees que tiene.

Intentaremos confirmar la recepción y publicar una corrección lo antes posible. Gracias por ayudar a que AeroPointer sea seguro.
