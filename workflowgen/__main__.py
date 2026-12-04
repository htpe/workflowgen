import sys

if len(sys.argv) > 1:  # command line export; the GUI (and Tk) is only loaded without arguments
    from .cli import main as cli_main

    sys.exit(cli_main())
else:
    from .app import main

    main()
