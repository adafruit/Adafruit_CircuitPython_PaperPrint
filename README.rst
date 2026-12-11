Introduction
============


.. image:: https://readthedocs.org/projects/adafruit-circuitpython-paperprint/badge/?version=latest
    :target: https://docs.circuitpython.org/projects/paperprint/en/latest/
    :alt: Documentation Status


.. image:: https://raw.githubusercontent.com/adafruit/Adafruit_CircuitPython_Bundle/main/badges/adafruit_discord.svg
    :target: https://adafru.it/discord
    :alt: Discord


.. image:: https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint/workflows/Build%20CI/badge.svg
    :target: https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint/actions
    :alt: Build Status


.. image:: https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json
    :target: https://github.com/astral-sh/ruff
    :alt: Code Style: Ruff

USB and WIFI integration with paper printers for CircuitPython.

Print pages on ordinary laser and inkjet printers that speak IPP (IPP Everywhere / AirPrint),
over the network or by USB (IPP-over-USB), with no computer or print server in between.
Pages are drawn with rectangles, lines, text (BDF fonts or ``terminalio.FONT``) and grey
images, rendered one row at a time, encoded as URF (Apple Raster, ``image/urf``) and
streamed to the printer, so a page never has to fit in RAM.

The printer must accept ``image/urf``: check ``document-format-supported`` with
``IppPrinter.get_attributes()``. Most printers sold as AirPrint compatible do.


Dependencies
=============
This driver depends on:

* `Adafruit CircuitPython <https://github.com/adafruit/circuitpython>`_

Optional, for boards with an AirLift (ESP32 co-processor) for Wi-Fi:

* `Adafruit CircuitPython ESP32SPI <https://github.com/adafruit/Adafruit_CircuitPython_ESP32SPI>`_

Please ensure all dependencies are available on the CircuitPython filesystem.
This is easily achieved by downloading
`the Adafruit library and driver bundle <https://circuitpython.org/libraries>`_
or individual libraries can be installed using
`circup <https://github.com/adafruit/circup>`_.

Hardware
========

* A printer that accepts ``image/urf`` over IPP: most AirPrint / IPP Everywhere laser and
  inkjet printers.
* For network printing: a board with native Wi-Fi (``socketpool``), or a board with an
  AirLift ESP32 co-processor such as the Fruit Jam.
* For USB printing: a board with USB host (``usb.core``), and a printer with an
  IPP-over-USB interface.

Installing from PyPI
=====================

On supported GNU/Linux systems like the Raspberry Pi, you can install the driver locally `from
PyPI <https://pypi.org/project/adafruit-circuitpython-paperprint/>`_.
To install for current user:

.. code-block:: shell

    pip3 install adafruit-circuitpython-paperprint

To install system-wide (this may be required in some cases):

.. code-block:: shell

    sudo pip3 install adafruit-circuitpython-paperprint

To install in a virtual environment in your current project:

.. code-block:: shell

    mkdir project-name && cd project-name
    python3 -m venv .venv
    source .env/bin/activate
    pip3 install adafruit-circuitpython-paperprint

Installing to a Connected CircuitPython Device with Circup
==========================================================

Make sure that you have ``circup`` installed in your Python environment.
Install it with the following command if necessary:

.. code-block:: shell

    pip3 install circup

With ``circup`` installed and your CircuitPython device connected use the
following command to install:

.. code-block:: shell

    circup install adafruit_paperprint

Or the following command to update an existing version:

.. code-block:: shell

    circup update

Usage Example
=============

Print a page on a network printer from a board with native Wi-Fi:

.. code-block:: python

    import socketpool
    import terminalio
    import wifi

    from adafruit_paperprint.font import BuiltinFont
    from adafruit_paperprint.page import Page, urf_document
    from adafruit_paperprint.printer import IppPrinter
    from adafruit_paperprint.tcp import TcpConnection

    font = BuiltinFont(terminalio.FONT)
    page = Page("na_letter_8.5x11in", dpi=100, scale=3)  # drawn at 100 dpi, printed at 300
    page.text(50, 50, "Hello from CircuitPython", font, scale=4)
    page.frame(40, 30, page.width - 80, 100, 2)

    pool = socketpool.SocketPool(wifi.radio)
    printer = IppPrinter(TcpConnection("192.168.1.100", 631, pool=pool))
    job = printer.print_job(urf_document([page]), job_name="hello")
    print(printer.wait(job["job-id"][0]).get("job-state-reasons"))

More examples, for USB printers, AirLift boards and finding printers on the network, are
in the examples folder.

Documentation
=============
API documentation for this library can be found on `Read the Docs <https://docs.circuitpython.org/projects/paperprint/en/latest/>`_.

For information on building library documentation, please check out
`this guide <https://learn.adafruit.com/creating-and-sharing-a-circuitpython-library/sharing-our-docs-on-readthedocs#sphinx-5-1>`_.

Contributing
============

Contributions are welcome! Please read our `Code of Conduct
<https://github.com/adafruit/Adafruit_CircuitPython_PaperPrint/blob/HEAD/CODE_OF_CONDUCT.md>`_
before contributing to help this project stay welcoming.
