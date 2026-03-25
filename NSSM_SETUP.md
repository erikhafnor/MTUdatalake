# NSSM Service Configuration

## HL7Parser Service

The HL7Parser service now writes its own rotating log files (`hl7parser.log`)
in the working directory (`C:\MTUdatalake`). NSSM stdout/stderr capture is
secondary but should be configured properly.

### Configure NSSM to capture stderr (currently going to NUL)

```cmd
nssm set HL7Parser AppStdout C:\MTUdatalake\hl7parser.out.log
nssm set HL7Parser AppStderr C:\MTUdatalake\hl7parser.err.log
nssm set HL7Parser AppRotateFiles 1
nssm set HL7Parser AppRotateSeconds 86400
nssm set HL7Parser AppRotateBytes 5000000
```

### Restart the service after updating code

```cmd
nssm restart HL7Parser
```

### Verify service is running

```cmd
nssm status HL7Parser
```

### Check logs

- Primary log (with rotation): `C:\MTUdatalake\hl7parser.log`
- NSSM stdout capture: `C:\MTUdatalake\hl7parser.out.log`
- NSSM stderr capture: `C:\MTUdatalake\hl7parser.err.log`
