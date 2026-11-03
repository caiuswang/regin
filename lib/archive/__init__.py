"""Cold archive packages: move an archived feature's bulk out of the hot DB.

`pack` writes and verifies a package before deleting anything, `restore`
verifies before inserting anything, and `registry` owns `archive_packages`.
"""
