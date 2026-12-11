Simple test
------------

Print a page on a network printer, by its IP address.

.. literalinclude:: ../examples/paperprint_simpletest.py
    :caption: examples/paperprint_simpletest.py
    :linenos:

USB printing
------------

Print a page on a USB printer with IPP-over-USB, from a board with USB host.

.. literalinclude:: ../examples/paperprint_usb_simpletest.py
    :caption: examples/paperprint_usb_simpletest.py
    :linenos:

Find printers
-------------

List the IPP printers on the local network with a one-shot mDNS query.

.. literalinclude:: ../examples/paperprint_discover.py
    :caption: examples/paperprint_discover.py
    :linenos:

Test page
---------

A printer test page (margins, scale, grey levels, text sizes). Run on its own, it renders
and encodes the page without a printer and reports the size and time.

.. literalinclude:: ../examples/paperprint_test_page.py
    :caption: examples/paperprint_test_page.py
    :linenos:
