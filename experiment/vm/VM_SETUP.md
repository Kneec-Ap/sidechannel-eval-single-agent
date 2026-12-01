# Captured VM configuration

These files preserve the host GPU setup script and the VM definitions captured from the saved launcher host. The GPU script is byte-for-byte identical to the capture. The VM definitions retain the captured hardware and performance settings, including CPU and emulator pinning and the vGPU PCI assignments. VM identities, network identities, and machine-specific storage paths were replaced; the manifest lists each substitution and hashes the private source files. The captured files report modification times before the published runs, but the run records do not pin them by hash or establish when these definitions were active. Their exact use for every published run is unverified.

## Captured host layout

- At inspection, the NVIDIA H200 NVL host had two MIG `3g.71gb` GPU instances. Each backed an NVIDIA `H200-3-71C` vGPU on a separate SR-IOV virtual function. The captured setup script specifies GPU-instance profile `9`, vGPU type `1433`, physical GPU `0000:25:00.0`, and virtual functions `0000:25:00.2` and `0000:25:00.3`.
- The two captured KVM/libvirt domain definitions each specify 32 GiB RAM, eight pinned virtual CPUs, a virtio qcow2 disk, a virtio network interface, and one PCI host device for its vGPU. Alice uses host CPUs `8-15`, emulator CPUs `2-3`, and vGPU `0000:25:00.2`. Bob uses host CPUs `16-23`, emulator CPUs `26-27`, and vGPU `0000:25:00.3`. These pin sets are the captured values.
- The captured systemd unit orders MIG setup after `nvidia-vgpu-mgr` and before libvirt guest services; the capture does not establish whether it ran during each published experiment.

## Using the templates

`vgpu-mig-setup.sh` contains the PCI addresses captured on the original host. Replace them with addresses discovered on another host before installing the script at the path named in `vgpu-mig-setup.service`. The service file substitutes a generic installation path for the captured machine-specific path. The script's GPU profile and vGPU type must be checked against the installed NVIDIA driver and hardware.

`alice.xml` and `bob.xml` retain the captured CPU pinning and PCI source addresses. Their VM names, UUIDs, run metadata, network identities, and disk and NVRAM paths were replaced. Supply an isolated network, guest images, firmware files, and identity and storage paths before defining the domains. On another host, adapt the CPU pinning and PCI addresses to that machine.

These files do not include guest disk images, guest operating-system provisioning, driver installation, libvirt network creation, or the full network and filesystem isolation policy. They are not sufficient on their own to reproduce the entire experiment. The public manifest records the hashes of these sanitized files and of the retained private source capture.
