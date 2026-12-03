"""Read macOS output transport for narrowly scoped USB timing fallback."""
import json
import subprocess


def output_transport(name):
    try:
        result=subprocess.run(['system_profiler','SPAudioDataType','-json'],check=True,
                              capture_output=True,text=True,timeout=10)
        devices=[device for group in json.loads(result.stdout).get('SPAudioDataType',[])
                 for device in group.get('_items',[])]
        matches=[d for d in devices if d.get('_name')==name and d.get('coreaudio_device_output',0)>0]
        if len(matches)==1:
            return matches[0].get('coreaudio_device_transport','unknown')
    except (OSError,subprocess.SubprocessError,ValueError,TypeError):
        pass
    return 'unknown'
