from setuptools import setup

setup(
    name="lanbeam",
    version="0.1.0",
    description="Zero-dependency LAN file drop: share a file/folder from your terminal with a QR code.",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    author="sxroom",
    url="https://github.com/Fgorrd/lanbeam",
    license="MIT",
    py_modules=["lanbeam"],
    python_requires=">=3.9",
    entry_points={"console_scripts": ["lanbeam=lanbeam:main"]},
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "Environment :: Console",
        "Topic :: Communications :: File Sharing",
        "Topic :: Utilities",
    ],
)
