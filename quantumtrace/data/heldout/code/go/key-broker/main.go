package main

import (
	"crypto/ecdh"
	"crypto/mlkem"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha3"
	"fmt"
)

const escrowBits = 4096

func escrowKey() (*rsa.PrivateKey, error) {
	return rsa.GenerateKey(rand.Reader, escrowBits)
}

func main() {
	dk, err := mlkem.GenerateKey1024()
	if err != nil {
		panic(err)
	}
	shared, ct := dk.EncapsulationKey().Encapsulate()

	peer, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		panic(err)
	}
	digest := sha3.Sum256(append(shared, ct...))
	escrow, err := escrowKey()
	if err != nil {
		panic(err)
	}
	fmt.Println(len(digest), peer.PublicKey() != nil, escrow.N.BitLen())
}
