%{!?python3_sitelib: %global python3_sitelib %(python3 -Ic "import sysconfig; print(sysconfig.get_path('purelib'))")}

Name:           llmctl
Version:        @VERSION@
Release:        1%{?dist}
Summary:        Cross-platform CLI to manage llama-server router presets, GGUF models, and skills
License:        MIT
URL:            https://github.com/Ana-Alonso/llmctl
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3 >= 3.11
Requires:       python3 >= 3.11

%description
Cross-platform CLI to manage llama.cpp router presets (models.ini),
Hugging Face GGUF models, hardware probes (NVIDIA, Apple Silicon, AMD, CPU),
centralized SKILL.md bundles, and local or remote llama-server instances.

%prep
%autosetup

%build
PYTHONPATH=%{_builddir}/%{name}-%{version}/src python3 -m llmctl completion bash > llmctl.bash
PYTHONPATH=%{_builddir}/%{name}-%{version}/src python3 -m llmctl completion zsh > _llmctl
PYTHONPATH=%{_builddir}/%{name}-%{version}/src python3 -m llmctl completion fish > llmctl.fish

%install
mkdir -p %{buildroot}%{_bindir}
mkdir -p %{buildroot}%{python3_sitelib}
mkdir -p %{buildroot}%{_datadir}/zsh/site-functions
mkdir -p %{buildroot}%{_datadir}/bash-completion/completions
mkdir -p %{buildroot}%{_datadir}/fish/vendor_completions.d

cp -r src/llmctl %{buildroot}%{python3_sitelib}/llmctl
find %{buildroot}%{python3_sitelib}/llmctl -name "__pycache__" -type d -exec rm -rf {} +
mkdir -p %{buildroot}%{python3_sitelib}/llmctl_cli-%{version}.dist-info
cat > %{buildroot}%{python3_sitelib}/llmctl_cli-%{version}.dist-info/METADATA << 'EOF'
Metadata-Version: 2.1
Name: llmctl-cli
Version: @VERSION@
Summary: Cross-platform CLI for llama-server router and GGUF models
License: MIT
Requires-Python: >=3.11
EOF

cat > %{buildroot}%{_bindir}/llmctl << 'EOF'
#!/usr/bin/env python3
import sys
from llmctl.cli import main

if __name__ == "__main__":
    sys.exit(main())
EOF

cat > %{buildroot}%{_bindir}/llmctl-hf << 'EOF'
#!/usr/bin/env python3
import sys
from llmctl.cli import main_add_compat

if __name__ == "__main__":
    sys.exit(main_add_compat())
EOF

cat > %{buildroot}%{_bindir}/llmctl-rm << 'EOF'
#!/usr/bin/env python3
import sys
from llmctl.cli import main_rm_compat

if __name__ == "__main__":
    sys.exit(main_rm_compat())
EOF

chmod 0755 %{buildroot}%{_bindir}/llmctl %{buildroot}%{_bindir}/llmctl-hf %{buildroot}%{_bindir}/llmctl-rm

install -m 0644 _llmctl %{buildroot}%{_datadir}/zsh/site-functions/_llmctl
install -m 0644 llmctl.bash %{buildroot}%{_datadir}/bash-completion/completions/llmctl
install -m 0644 llmctl.fish %{buildroot}%{_datadir}/fish/vendor_completions.d/llmctl.fish

%files
%license LICENSE
%doc README.md CHANGELOG.md
%{_bindir}/llmctl
%{_bindir}/llmctl-hf
%{_bindir}/llmctl-rm
%{python3_sitelib}/llmctl
%{python3_sitelib}/llmctl_cli-%{version}.dist-info
%{_datadir}/zsh/site-functions/_llmctl
%{_datadir}/bash-completion/completions/llmctl
%{_datadir}/fish/vendor_completions.d/llmctl.fish

%changelog
* Fri Dec 04 2026 Ana Alonso <98254574+Ana-Alonso@users.noreply.github.com> - @VERSION@-1
- Cross-platform pure-Python package rewrite (zero runtime dependencies)
