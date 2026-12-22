# Canon PIXMA TS705a · Doble cara en Fedora KDE

**Instalación por USB** · Adaptador local v2 · CUPS 2.4 · Python 3.11+

Proyecto independiente sin afiliación ni respaldo de Canon. Las marcas identifican la impresora compatible. El proyecto no incluye software del fabricante.

La Canon giraba el papel, pero imprimía las dos páginas en hojas distintas y dejaba ambos reversos en blanco. La misma prueba A4 salió bien en una sola hoja al enviar **PWG Raster**. El adaptador hace que CUPS use ese formato y conserva la cola de KDE. Sigue pendiente determinar por qué falla el otro recorrido.

> **Antes de empezar** · La Canon tiene que estar conectada por USB al ordenador en el que vas a imprimir. Si está enchufada al primer PC y el segundo solo la ve por red, detente aquí. El puerto local del primer PC no es accesible desde el segundo. Este procedimiento no configura Wi-Fi ni comparte impresoras.

## Si Linux Printing Support recorta el lado derecho

Si la vista previa sale bien pero la imagen horizontal se corta en el papel, consulta la [propuesta de corrección en Linux Printing Support](https://github.com/boss2236/linux-printing-support/pull/1) y la [rama de prueba](https://github.com/h2o7Y/linux-printing-support/tree/fix/landscape-sheets). El cambio gira la hoja antes de enviar el PDF a CUPS. El adaptador se ocupa del formato de impresión. Puedes usar cada proyecto por separado.

## 1. Preparar el equipo

Abre una terminal en la carpeta del proyecto que contiene `build.py`. Ejecuta los comandos de esta guía desde esa carpeta. Usa Konsole en tu sesión de KDE. No necesitas Linux Printing Support ni copiar nada de la configuración del primer PC.

En Fedora KDE convencional, instala los componentes que falten y arranca CUPS si estaba parado. Si utilizas Kinoite, estos comandos de instalación de paquetes no corresponden a tu sistema.

```bash
sudo dnf install python3 cups cups-client cups-filters ipp-usb
sudo systemctl start cups.service
```

Enciende la Canon y conecta el cable después de instalar los paquetes. Si ya estaba conectada y no aparece, reconéctala cuando haya terminado de imprimir. Deja una sola Canon de la serie TS700 conectada durante el alta.

```bash
ipp-usb status
lpstat -d
lpstat -v
```

Anota la impresora predeterminada anterior, si había alguna. En un equipo nuevo es normal que CUPS aún no muestre colas. El número de puerto de la Canon puede ser distinto al del otro ordenador.

## 2. Comprobar sin imprimir

```bash
python3 build.py
python3 ts700-pwg-adapter.pyz --comprobar
```

Busca **Canon TS700 por USB verificada**, **Detección sin usar el puerto guardado: OK** y **PWG Raster · 600 ppp · A4**. Si aparece un aviso o un error, revisa el apartado de diagnóstico antes de seguir.

## 3. Instalar sin borrar nada

```bash
python3 ts700-pwg-adapter.pyz --instalar
```

Ejecuta Python como usuario normal. El instalador solicita permiso para crear la cola local **TS700_IPP**. No requiere una cola anterior con un nombre concreto. Si ya existe TS700_IPP, se detiene para evitar sobrescribirla.

La salida debe incluir **Adaptador v2 · UUID verificado** y **TS700_IPP disponible**. El programa guarda el identificador de esta Canon en el segundo PC y registra un servicio de usuario que arranca al iniciar sesión. Conserva las demás colas y la impresora predeterminada.

## 4. Validar la doble cara en papel

Espera a que terminen los trabajos pendientes. Pon papel normal A4 y ejecuta el siguiente comando **una sola vez**. Es el único paso de la guía que imprime.

```bash
python3 ts700-pwg-adapter.pyz --prueba
```

**Resultado esperado** · Una hoja con «1 / ANVERSO» y «2 / REVERSO». En horizontal, pasa la hoja de derecha a izquierda como la página de un libro. El reverso debe leerse del derecho. Que CUPS acepte el trabajo solo confirma el envío.

Si salen dos hojas o la segunda cara está en blanco, conserva las colas originales. Comprueba el historial al final de esta guía antes de repetir.

## 5. Elegir la cola que funciona

Solo después de la prueba correcta, elige **una** de estas opciones según tu caso.

- **Ya había otra impresora predeterminada.** Haz que tu usuario prefiera TS700_IPP. Así los demás usuarios conservan sus preferencias.

  ```bash
  lpoptions -d TS700_IPP
  ```

- **Es la única impresora de un PC personal.** Si quieres que sea la predeterminada de CUPS para todo el equipo, ejecuta lo siguiente.

  ```bash
  sudo lpadmin -d TS700_IPP
  ```

Comprueba la selección con `lpstat -d`. Cierra y vuelve a abrir las aplicaciones. En Brave puede figurar como **TS700_IPP** y en Linux Printing Support como **Canon TS700 - IPP local PWG**. Selecciónala expresamente si la aplicación recuerda la cola antigua. Para la prueba usa doble cara automática con giro por el borde corto. Deja desactivado el dúplex manual.

Conserva las otras colas hasta confirmar el resultado desde tus aplicaciones. No hace falta crear TS700_PWG. Esta solución se ocupa del formato de impresión. El diseño, los márgenes y la orientación que componga cada aplicación son independientes.

## Diagnóstico sin gastar papel

```bash
python3 ~/.local/share/ts700-ipp-local/adaptador.zip --estado
systemctl --user is-active ts700-ipp-local.service
lpstat -W not-completed -o
lpstat -W completed -o | awk '$1 ~ /^TS700/ {print $1}' | sort -t- -k2,2nr | head -5
```

- Si aparece `TS700_IPP-…` en el historial, el trabajo se dirigió al adaptador. Si aparece `TS700_series-…`, se usó la cola anterior.
- Si no detecta la Canon, comprueba `ipp-usb status`, el cable y el encendido. Si hay dos Canon compatibles, desconecta la otra antes de instalar. No fijes el puerto 60001 ni copies el UUID de otro equipo.
- Si pide permiso y cancelas, pueden quedar archivos del servicio. Consulta `--estado` y usa `--quitar` antes de reinstalar si los archivos pertenecen a este adaptador.
- Si cambia el puerto local, el servicio busca el UUID guardado. Un cambio de impresora física requiere revisar la asociación. Si falla un envío, revisa la cola antes de repetirlo.

## Cómo deshacerlo

Espera a que la cola quede vacía. Si elegiste TS700_IPP para tu usuario y antes usabas otra impresora, vuelve a seleccionarla en KDE o ejecuta `lpoptions -d NOMBRE_ANTERIOR` sustituyendo el nombre. Si cambiaste la predeterminada del sistema y queda otra cola, restáurala con `sudo lpadmin -d NOMBRE_ANTERIOR`. Si TS700_IPP es la única cola, puedes retirarla directamente.

```bash
python3 ts700-pwg-adapter.pyz --quitar
```

Se retiran la cola del adaptador, su servicio y sus archivos propios. Los paquetes de Fedora se conservan.

## Alcance y referencias

Preparado para un ordenador personal de confianza con sesión de usuario activa. CUPS ve un destino IPP local en 127.0.0.1, puerto 18685. El servicio no autentica a otros usuarios del mismo equipo. No lo expongas a la red. El UUID permite reconocer la impresora y no constituye una credencial. No se ha certificado su compatibilidad con CUPS 3.

En el primer PC se comprobó la impresión física por PWG y se verificó la identidad de la Canon con el servicio v2. La instalación de esta edición se ensayó con CUPS 2.4.21, impresoras simuladas y un sustituto de systemd. Falta validar el segundo PC con papel real. El repositorio incluye el código Python, pruebas y la licencia MIT. El proyecto se ha desarrollado con asistencia de IA.

- [OpenPrinting · caso similar en la TS705, incidencia 345](https://github.com/OpenPrinting/cups-filters/issues/345)
- [OpenPrinting · funcionamiento de ipp-usb](https://github.com/OpenPrinting/ipp-usb)
- [Fedora · paquete ipp-usb](https://packages.fedoraproject.org/pkgs/ipp-usb/ipp-usb/)
- [CUPS · impresora predeterminada del usuario](https://openprinting.github.io/cups/doc/man-lpoptions.html) y [administración de colas](https://openprinting.github.io/cups/doc/man-lpadmin.html)
- [Canon · doble cara de la serie TS700](https://ij.manual.canon/ij/webmanual/PrinterDriver/W/TS700%20series/1.0/ES/PPG/dg-c_duplex.html)
