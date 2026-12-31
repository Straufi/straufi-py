# Changelog

## [0.2.0](https://github.com/Straufi/straufi-py/compare/v0.1.0...v0.2.0) (2026-12-31)


### Features

* **cli:** add backtest wait and backtest list --status ([50ac180](https://github.com/Straufi/straufi-py/commit/50ac180cf2488d88b17b942ae3c97224f8087219))
* **cli:** add straufi usage and build quota checks ([b1f5b02](https://github.com/Straufi/straufi-py/commit/b1f5b02b05adbb1a1a32243a8e9eb51800d459ce))
* **cli:** update usage command and quota checks ([4d520ca](https://github.com/Straufi/straufi-py/commit/4d520ca6faf031115526e348ad743d851cf7c00a))
* **sdk:** add get_open_orders() and get_holdings() ([96394c8](https://github.com/Straufi/straufi-py/commit/96394c8aa9233bcb9b82f06e7f6827b71593acb4))
* **sdk:** add new helper methods ([51f9db6](https://github.com/Straufi/straufi-py/commit/51f9db63404a022b1a8911d8b2b62ffaf1109875))


### Bug Fixes

* **cli:** don't crash on a strategy never deployed ([bf71de6](https://github.com/Straufi/straufi-py/commit/bf71de60098d70736d3449bcdfc1cea77390341c))


### Documentation

* improve prose, docstrings, comments, and CLI messages ([198fb5a](https://github.com/Straufi/straufi-py/commit/198fb5afc1e4e32af320702f767bb5ef62063ac3))
* **sdk:** fix get_df docstring ([b85e4e4](https://github.com/Straufi/straufi-py/commit/b85e4e4f8c536d011c1dbec3fd388a79cfc64605))

## [0.1.0](https://github.com/Straufi/straufi-py/compare/v0.1.0...v0.1.0) (2026-12-13)


### Features

* add py3.15 support ([e00232f](https://github.com/Straufi/straufi-py/commit/e00232fb6a453b5adf57c5b19a2f7fb689c21655))
* **backtest:** show new backtest metrics ([cb1cbac](https://github.com/Straufi/straufi-py/commit/cb1cbac867e908a67628168e9b8ebf05103212fa))
* display backtest fees ([2ca3211](https://github.com/Straufi/straufi-py/commit/2ca3211d4aaf1d8f683461416ba3ad162f6ded18))
* improve template strategy ([8b197d4](https://github.com/Straufi/straufi-py/commit/8b197d4b80ab6403e08c282a8ec88e3d5c307891))
* **indicators:** add 19 indicators ([19f9438](https://github.com/Straufi/straufi-py/commit/19f9438b464b26c831ef2da207ef91051c7f008c))
* init creates a git repository and commits the project in it ([3950e8b](https://github.com/Straufi/straufi-py/commit/3950e8ba57cbdabd4c777ba97a64444fcd6dc125))
* init defaults to the current directory, and links to the strategy on the webapp ([145ccc7](https://github.com/Straufi/straufi-py/commit/145ccc7b0b58d5f09cdfd733a6d5d6079329cba6))


### Bug Fixes

* limit maker orders default to the GTC time in force ([500dde9](https://github.com/Straufi/straufi-py/commit/500dde9b66f5f7d0607c8816e6e0e80033466114))


### Documentation

* add AGENTS.md to template strategy, and improve the README ([cba171f](https://github.com/Straufi/straufi-py/commit/cba171f46169a955158ca65e2ade104f1a439198))


### Continuous Integration

* automate releases with release-please + add nightly builds ([cebfc13](https://github.com/Straufi/straufi-py/commit/cebfc13b5c7168647368855dafe4dc3f64301738))

## [0.1.0a2](https://github.com/Straufi/straufi-py/compare/v0.1.0a1...v0.1.0a2) (2026-11-27)


### Features

* add --json output to every command ([4812e20](https://github.com/Straufi/straufi-py/commit/4812e209666b11818eb3ef41d9ee454cccde2d2b))
* add the instruments command ([a7f1de0](https://github.com/Straufi/straufi-py/commit/a7f1de017cbb022af42c8e77c574980c88184f4e))
* run, list, show, cancel and read the logs of backtests from the terminal ([0e10ae4](https://github.com/Straufi/straufi-py/commit/0e10ae4f30092644f057bfed2a81f9d50ad59424))
* deploy builds from the terminal ([fac5638](https://github.com/Straufi/straufi-py/commit/fac5638da8287a3c741a086627567981dbede1e9))

## 0.1.0a1 (2026-11-22)


### Features

* initialize straufi python package ([8eecaa6](https://github.com/Straufi/straufi-py/commit/8eecaa635463086445114a9150c261eed21f615a))


### Documentation

* improve docstrings to auto-generate the documentation ([afb0aa2](https://github.com/Straufi/straufi-py/commit/afb0aa262ce87ba7778d19184095939bf15ee495))
