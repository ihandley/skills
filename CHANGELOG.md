# Changelog

## [0.12.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.11.1...ihandley-skills-v0.12.0) (2026-12-08)


### Features

* **ticketer:** read profile, sprint, title rules, and team epics from config ([#169](https://github.com/ihandley/skills/issues/169)) ([2b1232f](https://github.com/ihandley/skills/commit/2b1232f8793665e230e96f7a727532a76aeaa301))

## [0.11.1](https://github.com/ihandley/skills/compare/ihandley-skills-v0.11.0...ihandley-skills-v0.11.1) (2026-12-07)


### Bug Fixes

* **ticketer:** send a markdown table to Jira as an HTML table ([#167](https://github.com/ihandley/skills/issues/167)) ([74e5b4e](https://github.com/ihandley/skills/commit/74e5b4e58c2d77fb3c2e5fa1c62db34db1b0975e))

## [0.11.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.10.0...ihandley-skills-v0.11.0) (2026-11-20)


### Features

* **forecaster:** show each epic's sprint for its likely and due dates ([#160](https://github.com/ihandley/skills/issues/160)) ([4921707](https://github.com/ihandley/skills/commit/49217074c357d47f4d21b8670ac42f166e233d8a))
* **hooks:** ship Claude hooks from the plugin for stepper, pair, and alias ([#163](https://github.com/ihandley/skills/issues/163)) ([dbf3c2f](https://github.com/ihandley/skills/commit/dbf3c2fa6c60a80a1e11c6945b8c3f462fb1c7fb)), closes [#162](https://github.com/ihandley/skills/issues/162)

## [0.10.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.9.0...ihandley-skills-v0.10.0) (2026-11-19)


### Features

* **forecaster:** release the Jira-backed plan generator ([6f4a4c6](https://github.com/ihandley/skills/commit/6f4a4c6f86a85c256a4f87334a96b018e8b56451))

## [0.9.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.8.0...ihandley-skills-v0.9.0) (2026-11-10)


### Features

* **stepper:** amend a verified note and remove one item ([#139](https://github.com/ihandley/skills/issues/139)) ([93c827e](https://github.com/ihandley/skills/commit/93c827e3b3a0b38bbec4ed8c830e0e1babd008b0))
* **terse:** compress skill and move mechanical checks into check-dashes ([#136](https://github.com/ihandley/skills/issues/136)) ([7ec14e8](https://github.com/ihandley/skills/commit/7ec14e8d7ae2246103e836b6049aef1f93e62a1c))

## [0.8.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.7.0...ihandley-skills-v0.8.0) (2026-11-05)


### Features

* **compressor:** accept a candidate by a rule walk ([#127](https://github.com/ihandley/skills/issues/127)) ([5659224](https://github.com/ihandley/skills/commit/5659224b4059cf4d07643af5af728b5cec3bde93))
* **pair:** replace understand so pair is the only entry ([#134](https://github.com/ihandley/skills/issues/134)) ([13450ad](https://github.com/ihandley/skills/commit/13450adc4458ef94e20e867b14755f663478c219))
* **stepper:** list is the index and status is the item table ([#129](https://github.com/ihandley/skills/issues/129)) ([162d10c](https://github.com/ihandley/skills/commit/162d10c1066d093d7f915f43b984e26e1d68de56))


### Bug Fixes

* **pair:** one rule for skipping the confirm ([#135](https://github.com/ihandley/skills/issues/135)) ([9498dff](https://github.com/ihandley/skills/commit/9498dff488a570bcfb03857d182b75a9202e5514))

## [0.7.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.6.1...ihandley-skills-v0.7.0) (2026-11-03)


### Features

* **compressor:** write a document only when the candidate is defended ([#125](https://github.com/ihandley/skills/issues/125)) ([959e30e](https://github.com/ihandley/skills/commit/959e30ec7ec3ec7eb5a2e5e0fd6768b612b00e08))
* **terse:** open in reading order and ask for the action ([#124](https://github.com/ihandley/skills/issues/124)) ([538a97d](https://github.com/ihandley/skills/commit/538a97df3c2be4931f87959a77f8bf473214f5c8))
* **terse:** show the shape of a change in the PR body ([#121](https://github.com/ihandley/skills/issues/121)) ([b112a64](https://github.com/ihandley/skills/commit/b112a640c21edb864254a3ca80dcb2fa6a9f548d))


### Bug Fixes

* **stepper:** a stop reminder says to add nothing ([#123](https://github.com/ihandley/skills/issues/123)) ([59e9cbc](https://github.com/ihandley/skills/commit/59e9cbc30239648c653cb46da5c5f8e5f2a97d2f))

## [0.6.1](https://github.com/ihandley/skills/compare/ihandley-skills-v0.6.0...ihandley-skills-v0.6.1) (2026-11-03)


### Bug Fixes

* **stepper:** a reminder does not grow a second brief ([#119](https://github.com/ihandley/skills/issues/119)) ([a25055b](https://github.com/ihandley/skills/commit/a25055bb989b637b8c92c6ed6d7fe4e4d98ff6c4))

## [0.6.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.5.0...ihandley-skills-v0.6.0) (2026-11-03)


### Features

* **ticketer:** require a legal parent when a parent ladder is configured ([#116](https://github.com/ihandley/skills/issues/116)) ([4f4263b](https://github.com/ihandley/skills/commit/4f4263b7d71437634e7f36de5bb6b38bf57b3b9d))

## [0.5.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.4.1...ihandley-skills-v0.5.0) (2026-11-03)


### Features

* **sitting:** a sitting is one command, and the walk runs in the terminal ([#107](https://github.com/ihandley/skills/issues/107)) ([08dca6e](https://github.com/ihandley/skills/commit/08dca6e73467f2c7d0b688665e0d8ddebef2d548))

## [0.4.1](https://github.com/ihandley/skills/compare/ihandley-skills-v0.4.0...ihandley-skills-v0.4.1) (2026-11-02)


### Bug Fixes

* **stepper:** a status request reads the home store ([#96](https://github.com/ihandley/skills/issues/96)) ([8a62320](https://github.com/ihandley/skills/commit/8a6232039fcd1ff05396cf7b9fa312b18f337ae4))

## [0.4.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.3.0...ihandley-skills-v0.4.0) (2026-10-28)


### Features

* **pair:** ground each question in the excerpt it uses ([#88](https://github.com/ihandley/skills/issues/88)) ([ac927bb](https://github.com/ihandley/skills/commit/ac927bba362ae5609728933cd6c16561d3b3fb80))

## [0.3.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.2.0...ihandley-skills-v0.3.0) (2026-10-28)


### Features

* a check command enforces the promotion rules ([#51](https://github.com/ihandley/skills/issues/51)) ([#69](https://github.com/ihandley/skills/issues/69)) ([701c8e8](https://github.com/ihandley/skills/commit/701c8e8281b008b58b17215852fe6c0174d92945))
* add tidy to the productivity bucket ([#14](https://github.com/ihandley/skills/issues/14)) ([9904eca](https://github.com/ihandley/skills/commit/9904eca118fcb7d850c5c24fc322864ead9607d3))
* **alias:** cache names, ids, and pronouns from configured tools ([#30](https://github.com/ihandley/skills/issues/30)) ([b2e5671](https://github.com/ihandley/skills/commit/b2e5671ca27885c01dcf0829ad1fe0c00a1a8f4d))
* **alias:** promote the skill into productivity ([#35](https://github.com/ihandley/skills/issues/35)) ([3a87699](https://github.com/ihandley/skills/commit/3a876997762856e35bb25bc97e7fcf90905ce438))
* **dependabot-review:** review a dependency bump and file the ticket ([#57](https://github.com/ihandley/skills/issues/57)) ([2288183](https://github.com/ihandley/skills/commit/2288183b70db0058797ecac57114fcd63c1e6b8e))
* **friction:** review one pasted workflow and stop at the review ([#65](https://github.com/ihandley/skills/issues/65)) ([bd125f9](https://github.com/ihandley/skills/commit/bd125f9acbdfd2f133f166a20c5da4ef93fe0772))
* generate rewrites the promotion lists ([#52](https://github.com/ihandley/skills/issues/52)) ([#70](https://github.com/ihandley/skills/issues/70)) ([c9e4647](https://github.com/ihandley/skills/commit/c9e46476d5111451c8a54c0162043667f8fe9e9a))
* **pr-queue:** a sitting walks open pull requests and you strike the item ([#62](https://github.com/ihandley/skills/issues/62)) ([#91](https://github.com/ihandley/skills/issues/91)) ([1ae253f](https://github.com/ihandley/skills/commit/1ae253f09f956df959c321fe275283e0802dcf6d))
* **pr-queue:** list the review queue from the team record ([#38](https://github.com/ihandley/skills/issues/38)) ([297a349](https://github.com/ihandley/skills/commit/297a34935334bbf51438e9623e22ae4f2f37a889))
* **pr-queue:** the script prints the Jira query and the stored Atlassian site ([#72](https://github.com/ihandley/skills/issues/72)) ([#94](https://github.com/ihandley/skills/issues/94)) ([ed992cb](https://github.com/ihandley/skills/commit/ed992cb74e4ededf973f96f656f414f9563512ed))
* **pr-queue:** track the open sprint and the last 7 days in one list ([#55](https://github.com/ihandley/skills/issues/55)) ([0237e16](https://github.com/ihandley/skills/commit/0237e16bb0206cf3dbec9e6acecad9f5cdbecdd0))
* **pr-review:** load the LiveViewTech review skill for a pull request ([#24](https://github.com/ihandley/skills/issues/24)) ([97275ff](https://github.com/ihandley/skills/commit/97275ff7d5b6a2da7cbdb58c7fe4b029897c3bc3))
* **promotion:** check fails when the host-module copies differ ([#48](https://github.com/ihandley/skills/issues/48)) ([#85](https://github.com/ihandley/skills/issues/85)) ([49d7c99](https://github.com/ihandley/skills/commit/49d7c994753f201fd7d07cdead2392396199d8ce))
* **stepper:** keep contexts in the home store ([#84](https://github.com/ihandley/skills/issues/84)) ([488b0a2](https://github.com/ihandley/skills/commit/488b0a2d9610e5660a7db4bfa2967ddaa91d5f34))
* **stepper:** show status as one row per item ([#59](https://github.com/ihandley/skills/issues/59)) ([ee99ea6](https://github.com/ihandley/skills/commit/ee99ea6aa143458ac81c680be8b241f7013d0f99))
* **stepper:** stick to one ordered list and brief before a new start ([#34](https://github.com/ihandley/skills/issues/34)) ([85b952a](https://github.com/ihandley/skills/commit/85b952a267be145509f89b4434df55bb6a697760))
* **ticketer:** add required_by_type config ([#22](https://github.com/ihandley/skills/issues/22)) ([8ed6a3d](https://github.com/ihandley/skills/commit/8ed6a3d607a1a1682c695349c675283eee0661ac))
* **ticketer:** resolve config from a central mappings file ([#17](https://github.com/ihandley/skills/issues/17)) ([e51ad09](https://github.com/ihandley/skills/commit/e51ad095d034bb2ac757bc9fb4c879269b504026)), closes [#16](https://github.com/ihandley/skills/issues/16)
* **understand:** hold the turn until the learner releases it ([#29](https://github.com/ihandley/skills/issues/29)) ([d1d8d94](https://github.com/ihandley/skills/commit/d1d8d94e6a235f2bd70e7884f6324b320fcde992))
* **understand:** replace chad-learn with portion-at-a-time learning ([#23](https://github.com/ihandley/skills/issues/23)) ([bc983d4](https://github.com/ihandley/skills/commit/bc983d442d1608421d973443470567819af0451c))


### Bug Fixes

* **pr-queue:** build the list with a script, stop on empty search, record run time ([#60](https://github.com/ihandley/skills/issues/60)) ([#86](https://github.com/ihandley/skills/issues/86)) ([c21fe9a](https://github.com/ihandley/skills/commit/c21fe9a9477f030e4fd7c249535d8453cc577808))
* **pr-queue:** capture the list in the script and take Jira as lines ([#61](https://github.com/ihandley/skills/issues/61)) ([#90](https://github.com/ihandley/skills/issues/90)) ([9e1e998](https://github.com/ihandley/skills/commit/9e1e99856917be77aabe9a01b98675c748c92a30))
* **pr-queue:** count the daily repos' old pull requests, not the whole org ([#73](https://github.com/ihandley/skills/issues/73)) ([#93](https://github.com/ihandley/skills/issues/93)) ([8da7c58](https://github.com/ihandley/skills/commit/8da7c58c1d52f2990b44300bb9c105b174e23314))
* **pr-queue:** drop repeated columns from the queue table ([#53](https://github.com/ihandley/skills/issues/53)) ([0b4138e](https://github.com/ihandley/skills/commit/0b4138ef44b82a471c67621494855848752e72c5))
* **pr-queue:** link the key cell to the pull request ([#39](https://github.com/ihandley/skills/issues/39)) ([16f0b3a](https://github.com/ihandley/skills/commit/16f0b3acc9903c20f264a9e0479fa11c59687d64))
* **pr-queue:** take the viewer from GitHub and the session from the hook ([#58](https://github.com/ihandley/skills/issues/58)) ([660fd78](https://github.com/ihandley/skills/commit/660fd78eb3680757c43670d5a1d077e463c35320))
* **stepper:** add never activates an item that depends on a blocked item ([#41](https://github.com/ihandley/skills/issues/41)) ([#76](https://github.com/ihandley/skills/issues/76)) ([cd69e36](https://github.com/ihandley/skills/commit/cd69e3675278ec2cc1a3766e35b3365f1d1a549d))
* **stepper:** an unrelated conversation creates no files ([#42](https://github.com/ihandley/skills/issues/42)) ([#77](https://github.com/ihandley/skills/issues/77)) ([53d4e33](https://github.com/ihandley/skills/commit/53d4e331a8207446fa02823dc53d354ef0d6d1cd))
* **stepper:** capture archives a closed context with the same id ([#18](https://github.com/ihandley/skills/issues/18)) ([#19](https://github.com/ihandley/skills/issues/19)) ([ffd1ece](https://github.com/ihandley/skills/commit/ffd1ecefa28de391d1bfebf28612f76a4d060217))
* **stepper:** capture takes the next free default id when one is open ([#20](https://github.com/ihandley/skills/issues/20)) ([#21](https://github.com/ihandley/skills/issues/21)) ([6167808](https://github.com/ihandley/skills/commit/61678080a97275c9fddfe883ecd5915ee13c36c2))
* **stepper:** point the CLI at the project root the hook registered ([#33](https://github.com/ihandley/skills/issues/33)) ([aaf0368](https://github.com/ihandley/skills/commit/aaf03688e164d0c4c1458092651f6859aa8181ea))
* **stepper:** the hook and the CLI pick the same project root ([#43](https://github.com/ihandley/skills/issues/43)) ([#78](https://github.com/ihandley/skills/issues/78)) ([bffee6b](https://github.com/ihandley/skills/commit/bffee6be687ea6ac03ac0700e1a6ec46d518198d))
* **ticketer:** accept id-form select values that Jira accepts ([#36](https://github.com/ihandley/skills/issues/36)) ([#64](https://github.com/ihandley/skills/issues/64)) ([e884139](https://github.com/ihandley/skills/commit/e884139bb48b521ff56de7f1360fc49a97d559ec))
* **ticketer:** unsupported metadata kind returns a JSON error ([#49](https://github.com/ihandley/skills/issues/49)) ([#67](https://github.com/ihandley/skills/issues/67)) ([278c0ce](https://github.com/ihandley/skills/commit/278c0ce57379c787de630361819e2b2c22d4ce8e))

## [0.2.0](https://github.com/ihandley/skills/compare/ihandley-skills-v0.1.0...ihandley-skills-v0.2.0) (2026-10-14)


### Features

* version the plugin with release-please ([#12](https://github.com/ihandley/skills/issues/12)) ([06b3f9c](https://github.com/ihandley/skills/commit/06b3f9c1448fb8e40493d98ad9de7eb287b985f0))

## 0.1.0

Scaffold: bucket layout, Claude Code plugin manifests, and changesets. No skills yet.
