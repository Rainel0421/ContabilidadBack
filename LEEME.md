# YavoyStore Business Manager 2.0 — Cloud

Aplicación privada en español para inventario, entregas, depósitos COD, gastos, rentabilidad, alertas y reportes. Conserva el catálogo de diez productos de la versión 1.0. El inventario inicial no se presume: introdúcelo en Productos, o restaura un respaldo previo. No contiene credenciales reales ni datos históricos importados de Google Sheets.

## Estructura del proyecto

- `frontend/` contiene las pantallas HTML, los estilos y el JavaScript.
- `backend/` contiene el servidor Python, la API, la autenticación y el acceso a datos.
- `app.py` es el punto de entrada local. Desde la raíz, ejecuta `python app.py` y abre `http://127.0.0.1:8000`. El servidor lee `.env` y usa `local.db` en modo local.

## Publicar en Railway

1. Descomprime este ZIP. Crea un repositorio **privado** en GitHub y sube las carpetas `backend/` y `frontend/` junto con `Dockerfile`, `railway.toml`, `app.py` y `requirements.txt`. No subas `local.db`, respaldos JSON ni archivos `.env`.
2. En Railway crea un proyecto, añade un servicio PostgreSQL y un servicio desde el repositorio de GitHub. El Dockerfile instala las dependencias y ejecuta Gunicorn. `railway.toml` define la comprobación `/health`.
3. En Variables del servicio de la aplicación (no del servicio PostgreSQL), configura:

| Variable | Valor |
| --- | --- |
| DATABASE_URL | Referencia a DATABASE_URL del servicio PostgreSQL del mismo proyecto, por ejemplo `${{Postgres.DATABASE_URL}}` si el servicio se llama exactamente Postgres. Usa el selector de referencias de Railway. |
| SESSION_SECRET | Secreto aleatorio de al menos 32 caracteres; genera uno con `python3 -c 'import secrets; print(secrets.token_urlsafe(48))'`. |
| ADMIN_USER | Tu correo o nombre de usuario elegido. |
| ADMIN_PASSWORD | Contraseña propia, única, de al menos 12 caracteres (recomendados 20+). |
| ACCOUNTANT_USER | Usuario de contabilidad, opcional. |
| ACCOUNTANT_PASSWORD | Contraseña diferente, de al menos 12 caracteres (recomendados 20+). |

No configures `LOCAL_DEV` en Railway. No compartas DATABASE_URL ni SESSION_SECRET. Railway asigna PORT; no hace falta fijarlo.

4. Despliega. Consulta los logs y verifica que `/health` devuelve `{"ok":true}`. En Settings / Networking del servicio web genera un dominio público HTTPS. No expongas el servicio de base de datos mediante un dominio HTTP público.
5. Abre la URL HTTPS, inicia sesión como administrador y configura tus productos. Comprueba una entrega de prueba y anúlala. Accede desde otro dispositivo y verifica que los registros coincidan. Comprueba también la cuenta de contabilidad.
6. Habilita respaldos periódicos de PostgreSQL según las opciones de tu plan de Railway y descarga copias JSON desde la app. Prueba restauraciones primero en un proyecto de ensayo.

## Migrar de la versión 1.0

En la aplicación local, abre Respaldo y configuración y descarga el JSON. En Cloud, inicia como administrador y descarga un respaldo antes de restaurar. En Respaldo y configuración, selecciona Restaurar respaldo y elige el JSON de 1.0. La restauración **reemplaza todos los datos** del negocio; no combina registros. Comprueba inventario, depósitos y gastos tras restaurar. Si un archivo es rechazado por validaciones, consérvalo sin editar y revisa las inconsistencias. No importes entregas pasadas como nuevas salidas si tu inventario inicial ya las excluye.

## Roles

- Administrador: catálogo, inventario, movimientos, finanzas, anulaciones, reportes, restauración y auditoría de revisiones.
- Contabilidad: consulta de los datos, registro de nuevos movimientos y operaciones financieras, exportación y respaldo. No puede cambiar productos, anular ni editar operaciones anteriores ni restaurar.
- Esta edición permite una cuenta de cada rol, configuradas mediante variables. Cambiar la contraseña o SESSION_SECRET invalida las sesiones anteriores. No hay registro público, recuperación por email ni pantalla de alta de usuarios. Para más usuarios se necesita ampliar la gestión de cuentas.

## Uso y operación

El botón Actualizar recupera cambios de otros usuarios. Los cambios se guardan en PostgreSQL de forma atómica, con revisión optimista para impedir sobrescrituras simultáneas. Si ves un conflicto, actualiza, verifica el estado y vuelve a registrar la operación. El registro de auditoría muestra quién guardó cada revisión y cuándo (UTC); no es un historial detallado de cada campo. Las alertas se muestran en el panel al cargar o actualizar datos; no envían WhatsApp ni email. El sistema no sincroniza automáticamente Google Sheets, Whatalo, Klicoflow, Shopify ni Meta Ads. Los CSV son compatibles con Excel; usa Imprimir / PDF para obtener PDF.

Las entregas directas descuentan existencias; los despachos descuentan almacén y aumentan tránsito; la entrega de despacho reduce tránsito sin otro descuento; la devolución físicamente recibida vuelve al almacén. La utilidad conserva la lógica de la hoja original: depósitos menos costo de unidades entregadas, publicidad y otros gastos. No equivale a contabilidad fiscal de devengo.

## Probar localmente (opcional, Mac / Linux)

Requiere Python 3.10 o superior. En Terminal, entra a esta carpeta y ejecuta:

```bash
export LOCAL_DEV=1
export SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export ADMIN_USER=admin
export ADMIN_PASSWORD='CAMBIA-ESTA-CONTRASENA-DE-PRUEBA'
python3 app.py
```

Abre http://127.0.0.1:8000. El modo local usa SQLite y no requiere instalar dependencias. No lo expongas a Internet. Para detenerlo, Control+C. Si quieres conservar acceso con otra sesión, usa un secreto propio estable, no la contraseña de ejemplo.

Pruebas automatizadas locales (base de datos SQLite temporal):

```bash
python3 -m unittest -v test_app
```

Se verificaron acceso no autenticado, contraseña incorrecta, inicio de sesión, CSRF, registro de inventario, despacho/entrega/devolución, restricciones de contabilidad, rechazo de existencias negativas, conflicto de revisión y auditoría. También se validó la sintaxis JavaScript. El despliegue en Railway y las pruebas sobre PostgreSQL real quedan pendientes: no se ha creado una cuenta, proyecto, URL ni servicio de pago en tu nombre.

## Versión 2.1 — mercancía dañada o perdida
En Movimientos, pulsa Producto dañado o Producto perdido, selecciona el producto, cantidad, fecha y motivo. El selector Movimiento permite también registrar mercancía en tránsito. Las bajas descuentan únicamente del saldo correspondiente, no generan entregas ni ventas y se valoran al costo unitario registrado en el movimiento. El estado de resultados deduce estos costos por separado; no los registres además como gasto operativo. Los movimientos históricos `loss` se clasifican como pérdida de almacén y se incluyen en la utilidad del período correspondiente. Solo el administrador puede anular una baja; la anulación revierte el saldo y costo. Los respaldos anteriores siguen siendo compatibles.
