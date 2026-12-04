Name:           llmctl
Version:        0.1.0
Release:        1%{?dist}
Summary:        CLI helper to manage local LLM presets and llama-server via systemd
License:        MIT
URL:            https://github.com/Ana-Alonso/llmctl
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       bash, python3, curl, procps-ng

%description
Manage llama.cpp presets, Hugging Face GGUF models, VRAM/RAM status,
and systemd user units for llama-server.

%prep
%autosetup

%build
# Scripts listos para instalar

%install
mkdir -p %{buildroot}%{_bindir}
mkdir -p %{buildroot}%{_userunitdir}
mkdir -p %{buildroot}%{_datadir}/zsh/site-functions

install -m 0755 bin/llmctl bin/llmctl-hf bin/llmctl-rm %{buildroot}%{_bindir}/
[ -d systemd ] && install -m 0644 systemd/* %{buildroot}%{_userunitdir}/ || :
[ -f completions/_llmctl ] && install -m 0644 completions/_llmctl %{buildroot}%{_datadir}/zsh/site-functions/_llmctl || :

%files
%doc README.md
%{_bindir}/llmctl
%{_bindir}/llmctl-hf
%{_bindir}/llmctl-rm
%{_userunitdir}/*
%{_datadir}/zsh/site-functions/_llmctl

%changelog
* Fri Dec 04 2026 Ana Alonso <ana@example.com> - 0.1.0-1
- Initial RPM package for llmctl
