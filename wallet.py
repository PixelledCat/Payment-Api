"""BTC/LTC wallet generation: BIP39 mnemonic -> BIP44 P2PKH address + WIF key.

Mirrors StellarMM's src/wallets/{btc,ltc}Wallet.js.
"""

from bip_utils import Bip39MnemonicGenerator, Bip39SeedGenerator, Bip44, Bip44Coins, Bip44Changes


def generate_wallet(coin):
    """Return dict(mnemonic, address, private_key_wif) for a fresh wallet."""
    mnemonic = Bip39MnemonicGenerator().FromWordsNumber(12)
    seed = Bip39SeedGenerator(mnemonic).Generate()
    bip44_ctx = Bip44.FromSeed(seed, _coin_of(coin))
    account = bip44_ctx.Purpose().Coin().Account(0).Change(Bip44Changes.CHAIN_EXT).AddressIndex(0)
    return {
        "coin": coin,
        "mnemonic": str(mnemonic),
        "address": account.PublicKey().ToAddress(),
        "private_key_wif": account.PrivateKey().ToWif(),
    }


def _coin_of(coin):
    return {"BTC": Bip44Coins.BITCOIN, "LTC": Bip44Coins.LITECOIN}[coin.upper()]
