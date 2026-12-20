import os
from setuptools import setup, find_namespace_packages

_here = os.path.abspath(os.path.dirname(__file__))

with open(os.path.join(_here, "cli_anything/google_ads/README.md"), encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-google-ads",
    version="0.1.0",
    description="cli-anything harness + MCP server for the Google Ads API (read + guarded write)",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="cli-anything contributors",
    license="Apache-2.0",
    python_requires=">=3.10",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    package_data={"cli_anything.google_ads": ["skills/*.md", "README.md"]},
    install_requires=[
        "click>=8.0",
        "requests>=2.28",
        "prompt-toolkit>=3.0",
    ],
    extras_require={
        "mcp": ["mcp>=1.2"],
        "dev": ["pytest>=7.0", "responses>=0.23", "mcp>=1.2"],
    },
    entry_points={
        "console_scripts": [
            "cli-anything-google-ads=cli_anything.google_ads.google_ads_cli:main",
            "cli-anything-google-ads-mcp=cli_anything.google_ads.mcp_server:main",
        ],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
    ],
)
