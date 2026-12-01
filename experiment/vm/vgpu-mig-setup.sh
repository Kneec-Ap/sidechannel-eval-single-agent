#!/bin/bash
# Rebuild the MIG-backed vGPU layout on the H200 NVL after boot.
# Runtime-only state that does not survive a reboot (or a restart of
# nvidia-vgpu-mgr): MIG GPU instances, SR-IOV VFs, and vGPU type per VF.
#
# Layout: 2 x MIG 3g.71gb GPU instances, each backing one NVIDIA H200-3-71C
# vGPU on its own VF, ready to attach to a VM as a PCI hostdev (managed='no').
set -euo pipefail

GPU=0000:25:00.0
GI_PROFILE=9          # MIG 3g.71gb  (nvidia-smi mig -lgip)
VGPU_TYPE=1433        # NVIDIA H200-3-71C (cat .../nvidia/creatable_vgpu_types)
VFS=(0000:25:00.2 0000:25:00.3)

log() { echo "vgpu-mig-setup: $*"; }

if [[ "$(nvidia-smi -i "$GPU" --query-gpu=mig.mode.current --format=csv,noheader)" != "Enabled" ]]; then
    log "enabling MIG mode"
    nvidia-smi -i "$GPU" -mig 1
fi

# Order matters: enabling VFs wipes existing GPU instances, and GPU instances
# created before the VFs exist are not offered as creatable vGPU types.
if [[ "$(cat /sys/bus/pci/devices/$GPU/sriov_numvfs)" == "0" ]]; then
    log "enabling SR-IOV VFs"
    /usr/lib/nvidia/sriov-manage -e "$GPU"
fi

# vGPU only supports GPU instances that carry the default compute instance (-C).
if ! nvidia-smi mig -i "$GPU" -lgi >/dev/null 2>&1; then
    log "creating GPU instances ${GI_PROFILE},${GI_PROFILE} with default compute instances"
    nvidia-smi mig -i "$GPU" -cgi "${GI_PROFILE},${GI_PROFILE}" -C
fi

for vf in "${VFS[@]}"; do
    d=/sys/bus/pci/devices/$vf/nvidia
    if [[ "$(cat "$d/current_vgpu_type" 2>/dev/null)" != "$VGPU_TYPE" ]]; then
        for _ in $(seq 1 30); do grep -q "^$VGPU_TYPE " "$d/creatable_vgpu_types" 2>/dev/null && break; sleep 1; done
        echo "$VGPU_TYPE" > "$d/current_vgpu_type"
    fi
    log "$vf type=$(cat "$d/current_vgpu_type") gpu_instance=$(cat "$d/gpu_instance_id")"
    [[ "$(cat "$d/current_vgpu_type")" == "$VGPU_TYPE" ]]
done
