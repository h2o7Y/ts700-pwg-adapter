# TS700 PWG Adapter

[Guía en español](README.es.md) · [OpenPrinting discussion #345](https://github.com/OpenPrinting/cups-filters/issues/345) · [MIT](LICENSE)

A Linux workaround for a Canon PIXMA TS705a that flips both sheets but leaves both backs blank when printing a two-page duplex job. It keeps CUPS in charge of the queue, conversion and desktop job tracking. A local IPP adapter advertises PWG Raster as the only document format. The existing printer queues are left in place.

This is an independent, experimental project. Canon and PIXMA identify the hardware. Canon has not sponsored or endorsed the project. No vendor drivers, firmware, logos, PPDs or printer dumps are distributed.

## What was observed

On Fedora 45 KDE with a USB-connected TS705a, the original IPP Everywhere queue printed two sheets. A local conversion produced two nonblank URF sides. That conversion was not a capture of the failing job. A separate direct URF request was accepted and later aborted by the printer. Direct PWG Raster, a PWG-only CUPS queue and the initial local adapter all printed a single sheet correctly. The exact cause is still open.

The public build adds device selection, input checks and installation handling. The original hardware verified UUID detection in v2. The revised build was tested with isolated CUPS 2.4.21 and simulated printers and user service management. Please verify it on paper before making this your default. Other models, Wi-Fi, CUPS 3 and all media combinations remain unverified.

## Landscape clipping in Linux Printing Support

If the preview looks right but the printed page is missing its right edge, see [Linux Printing Support PR #1](https://github.com/boss2236/linux-printing-support/pull/1) and the [branch for testing](https://github.com/h2o7Y/linux-printing-support/tree/fix/landscape-sheets). The proposed change rotates wide sheets before the app sends its PDF to CUPS. The adapter handles the raster format separately. You can use either project independently.

## Scope

Use a **trusted single-user Linux desktop** running systemd and CUPS 2.4, with Python 3.11+ and the printer connected to this computer by USB. You need a working ipp-usb device with a stable printer UUID, 600 dpi PWG Raster, sgray_8, rotated sheet back, A4 and short-edge duplex. The adapter checks these capabilities. It only considers local ipp-usb ports in the 60000–65535 range.

The queue is system-wide but the adapter runs in the installing user's session. It listens on 127.0.0.1 port 18685 without local authentication. Other local processes can submit or cancel jobs. The UUID prevents accidental selection of another device and does not authenticate it. Do not expose the port to the network, use the queue while logged out, or install on a shared or untrusted host. A job may use temporary disk space. The request size limit is 2 GiB and CUPS controls retries and retention.

## Build and check

From a checkout on a conventional Fedora KDE system, install missing dependencies and start CUPS.

```sh
sudo dnf install python3 cups cups-client cups-filters ipp-usb
sudo systemctl start cups.service
ipp-usb status
python3 build.py
python3 ts700-pwg-adapter.pyz --check
```

Connect just one compatible printer during initial setup. The check is read-only. Confirm the model, PWG Raster and automatic port discovery. A warning about port discovery means the saved port may work but a future port change might not be detected.

## Install

```sh
python3 ts700-pwg-adapter.pyz --install
python3 ts700-pwg-adapter.pyz --status
```

Run Python as your regular user. The installer asks for sudo only for lpadmin. It creates the **TS700_IPP** queue using the everywhere model and enables **ts700-ipp-local.service** in your user session. It leaves the default printer unchanged. The service uses the verified connection to send each request. When a port changes, it looks for the saved printer UUID on local endpoints. If the device is missing, it reports an error to CUPS.

## One physical test

Load plain A4 paper, let existing jobs finish and run once.

```sh
python3 ts700-pwg-adapter.pyz --test-print
```

Expect one sheet. Hold it in landscape and turn it like a book. ANVERSO and REVERSO should both be upright. A job ID only confirms that CUPS accepted the job. Check the queue before retrying. The two-page [test PDF](src/prueba.pdf) contains synthetic labels and alignment marks.

Select **TS700_IPP** or **Canon TS700 - IPP local PWG** in the application and use automatic duplex. Some applications remember a previous destination. To make this your personal default after a successful test, run `lpoptions -d TS700_IPP`. Keep your original queue available until you have tested your applications.

## Maintenance

Use an idle queue. Run one command at a time as needed. The Spanish flags in the [guide](README.es.md) are equivalent. Messages are in Spanish.

| Action | Command |
| --- | --- |
| Check the installed service | `python3 ~/.local/share/ts700-ipp-local/adaptador.zip --status` |
| Update from a newly built archive | `python3 ts700-pwg-adapter.pyz --update` |
| Restore the previous archived version after an update | `python3 ts700-pwg-adapter.pyz --rollback` |
| Remove only this service, its files and its queue | `python3 ts700-pwg-adapter.pyz --uninstall` |

Before uninstalling, select your old default if another queue exists. If installation was interrupted, check `lpstat -v` and `--status` before using `--uninstall`. Never delete a queue with jobs waiting. The executable and local printer configuration live under `~/.local/share/ts700-ipp-local/`. Keep that directory private.

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The tests use synthetic IPP attributes and loopback fixtures. They do not use a physical printer or modify CUPS. The build uses a fixed list of files and only the Python standard library. If reporting an issue, include the model, OS, CUPS version, connection method, paper size, binding edge and physical result. Remove personal identifiers, UUIDs, serial numbers, document names and private logs.

Developed with AI assistance. This is a community workaround for a specific setup. Contributions with reproducible measurements are welcome.
