from setuptools import setup, find_packages

setup(
    name="viewnc",
    version="0.1.0",
    description="Interactive iris data viewer for NetCDF, PP and GRIB files",
    author="Prince Xavier",
    packages=find_packages(),
    include_package_data=True,
    package_data={
        "viewnc": [
            "templates/*.html",
            "static/*.css",
            "static/*.js",
        ]
    },
    install_requires=[
        "scitools-iris>=3.0",
        "flask>=3.0",
        "numpy",
        "cartopy",
        "netCDF4",
    ],
    extras_require={
        "grib": ["iris-grib", "eccodes"],
        "test": ["pytest"],
    },
    entry_points={
        "console_scripts": [
            "viewnc=viewnc.cli:main",
        ]
    },
    python_requires=">=3.9",
)
