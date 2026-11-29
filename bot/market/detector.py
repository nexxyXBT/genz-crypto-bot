import re
from typing import Optional, Tuple

# EVM address: 0x followed by 40 hex chars
EVM_REGEX = re.compile(r"\b(0x[a-fA-F0-9]{40})\b")

# Solana address: Base58 string, 32-44 chars (no 0, O, I, l)
SOL_REGEX = re.compile(r"\b([1-9A-HJ-NP-Za-km-z]{32,44})\b")


def extract_contract_address(text: str) -> Optional[Tuple[str, str]]:
    '''
    Extract the first contract address from user text.
    Returns (address, hint_chain_type) where hint_chain_type is 'evm' or 'solana',
    or None if no contract address is found.
    '''
    if not text:
        return None

    evm_match = EVM_REGEX.search(text)
    if evm_match:
        return evm_match.group(1), "evm"

    for sol_match in SOL_REGEX.finditer(text):
        candidate = sol_match.group(1)
        has_digit = any(c.isdigit() for c in candidate)
        has_upper = any(c.isupper() for c in candidate)
        has_lower = any(c.islower() for c in candidate)
        if has_digit and (has_upper or has_lower):
            return candidate, "solana"

    return None
