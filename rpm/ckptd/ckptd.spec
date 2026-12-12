Name:          ckptd
Version:       0.1.0
Release:       1
Summary:       Periodic checkpoint framework on top of CRIU
License:       GPL-2.0-or-later
URL:           https://github.com/KINGFIOX/criu
Source0:       %{name}-%{version}.tar.gz
BuildRequires: python3-devel python3-setuptools python3-pip python3-wheel
Requires:      python3 criu crit
BuildArch:     noarch

%description
A periodic checkpointing framework built on CRIU: incremental snapshots,
checkpoint retention/merge policy, and multi-machine migration.

%prep
%autosetup -n %{name}-%{version}

%build
%pyproject_build

%install
%pyproject_install

%files
%{_bindir}/ckptd
%{python3_sitelib}/ckptd/
%{python3_sitelib}/ckptd-*.dist-info/

%changelog
* Fri Dec 12 2026 KINGFIOX <wangfiox@gmail.com> - 0.1.0-1
- initial packaging of ckptd checkpoint framework
